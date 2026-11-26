"""Universal confirm-before-write workflow.

Every insert / update / delete in the application (doctors, users, patients, appointments, availability, clinical
records, settings) goes through the same three steps:

  propose(...)  validate everything, then store a server-side pending action
                (ID, user, role, operation, target, proposed changes, "before" snapshot, preview, expiry)
  confirm(id)   explicit click by the signed-in user who proposed it (or a Super Admin): checks the session user,
                their permission for this operation, expiry and status, then runs the registered executor, which
                re-validates against the current data and writes in a transaction. Runs at most once.
  cancel(id)    discards it

The language model can only call propose-style tools; there is no confirm tool, and a "yes" in the conversation is
never treated as a confirmation.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable

from . import auth, cache, store

CONFIRM_LOCK = threading.Lock()


@dataclass
class Op:
    domain: str
    kind: str
    perms: tuple[str, ...]          # any of these permissions may confirm
    execute: Callable[[dict, dict], dict]
    label: str = ""


OPS: dict[tuple[str, str], Op] = {}


def register(domain: str, kind: str, perms: tuple[str, ...], execute: Callable[[dict, dict], dict], label: str = "") -> None:
    OPS[(domain, kind)] = Op(domain, kind, perms, execute, label or f"{domain}.{kind}")


def ttl() -> int:
    return store.setting_int("pending_action_ttl_seconds")


def propose(domain: str, kind: str, user: dict | None, payload: dict, preview: dict, *, before: dict | None = None, target_id: str = "",
            origin: str = "ui", session_id: str = "") -> dict:
    op = OPS.get((domain, kind))
    if not op:
        return {"ok": False, "error": f"Unknown operation {domain}.{kind}."}
    if user is not None and not any(auth.has(user, p) for p in op.perms):
        store.audit(f"{domain}.{kind}", "denied", {"stage": "propose"}, user=user, domain=domain, target_id=target_id, origin=origin)
        return {"ok": False, "error": "You do not have permission for this operation.", "forbidden": True}
    aid = "ACT-" + uuid.uuid4().hex[:10].upper()
    now = time.time()
    life = ttl()
    preview = {"operation": op.label, **preview}
    with store.tx() as c:
        c.execute("""INSERT INTO pending_actions (action_id, kind, doctor_id, payload, before, preview, created_at, expires_at, status, origin, session_id,
                     result, executed_at, user_id, username, role, domain, target_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (aid, kind, target_id if domain == "doctor" else "", json.dumps(payload, ensure_ascii=False, default=str),
                   json.dumps(before, ensure_ascii=False, default=str) if before else "", json.dumps(preview, ensure_ascii=False, default=str),
                   now, now + life, "pending", origin, session_id or "", "", None, (user or {}).get("user_id", ""), (user or {}).get("username", ""),
                   (user or {}).get("role", ""), domain, target_id))
        store.audit(f"{domain}.{kind}", "proposed", {"summary": preview.get("summary")}, user=user, action_id=aid, domain=domain,
                    target_id=target_id, origin=origin, session_id=session_id, c=c)
    return {"ok": True, "action_id": aid, "domain": domain, "kind": kind, "status": "pending", "expires_in_seconds": life, **preview}


def get(action_id: str) -> dict | None:
    r = store.row("SELECT * FROM pending_actions WHERE action_id=?", (action_id,))
    if not r:
        return None
    r["domain"] = r.get("domain") or "doctor"
    r["preview"] = json.loads(r["preview"] or "{}")
    r["payload"] = json.loads(r["payload"] or "{}")
    r["before"] = json.loads(r["before"]) if r["before"] else None
    r["result"] = json.loads(r["result"]) if r["result"] else None
    return r


def _set_status(action_id: str, status: str, result: Any = None) -> None:
    store.execute("UPDATE pending_actions SET status=?, result=?, executed_at=? WHERE action_id=?",
                  (status, json.dumps(result, ensure_ascii=False, default=str) if result is not None else "", time.time(), action_id))


def _may_act(a: dict, user: dict) -> str | None:
    op = OPS.get((a["domain"], a["kind"]))
    if not op:
        return "Unknown operation."
    if a.get("user_id") and a["user_id"] != user["user_id"] and user["role"] != "admin":
        return "Only the person who prepared this change (or a Super Admin) can confirm or cancel it."
    if not any(auth.has(user, p) for p in op.perms):
        return "You do not have permission for this operation."
    return None


def confirm(action_id: str, user: dict, origin: str = "ui-click") -> dict:
    with CONFIRM_LOCK:                                   # one execution at a time; double clicks cannot race
        a = get(action_id)
        if not a:
            return {"ok": False, "error": "Unknown action ID."}
        why = _may_act(a, user)
        if why:
            store.audit(f"{a['domain']}.{a['kind']}", "denied", {"stage": "confirm", "reason": why}, user=user, action_id=action_id,
                        domain=a["domain"], target_id=a.get("target_id") or "", origin=origin)
            return {"ok": False, "error": why, "forbidden": True}
        if a["status"] == "executed":
            return {"ok": True, "already_executed": True, "result": a["result"]}
        if a["status"] != "pending":
            return {"ok": False, "error": f"This action is {a['status']} and can no longer be confirmed."}
        if time.time() > a["expires_at"]:
            _set_status(action_id, "expired")
            store.audit(f"{a['domain']}.{a['kind']}", "expired", {}, user=user, action_id=action_id, domain=a["domain"], target_id=a.get("target_id") or "")
            return {"ok": False, "error": f"This confirmation expired ({ttl() // 60} minutes). Please prepare the change again."}
        op = OPS[(a["domain"], a["kind"])]
        try:
            result = op.execute(a, user)
        except ValueError as e:
            store.audit(f"{a['domain']}.{a['kind']}", "failed", {"error": str(e)}, user=user, action_id=action_id, domain=a["domain"],
                        target_id=a.get("target_id") or "", origin=origin, session_id=a["session_id"])
            return {"ok": False, "error": str(e)}
        _set_status(action_id, "executed", result)
        if a["domain"] in ("doctor", "patient", "user"):   # these change hospital.db (doctors / patient_index) -> drop cached aggregates
            cache.invalidate()
        store.audit(f"{a['domain']}.{a['kind']}", "success", {"summary": a["preview"].get("summary"), "payload": a["payload"], "before": a["before"],
                                                              "result": result}, user=user, action_id=action_id, domain=a["domain"],
                    target_id=result.get("target_id") or a.get("target_id") or "", origin=origin, session_id=a["session_id"])
        return {"ok": True, "result": result}


def cancel(action_id: str, user: dict, origin: str = "ui-click") -> dict:
    with CONFIRM_LOCK:
        a = get(action_id)
        if not a:
            return {"ok": False, "error": "Unknown action ID."}
        why = _may_act(a, user)
        if why:
            return {"ok": False, "error": why, "forbidden": True}
        if a["status"] != "pending":
            return {"ok": False, "error": f"This action is already {a['status']}."}
        _set_status(action_id, "cancelled")
        store.audit(f"{a['domain']}.{a['kind']}", "cancelled", {"summary": a["preview"].get("summary")}, user=user, action_id=action_id,
                    domain=a["domain"], target_id=a.get("target_id") or "", origin=origin, session_id=a["session_id"])
        return {"ok": True, "status": "cancelled"}


def list_pending(user: dict, session_id: str | None = None) -> list[dict]:
    w, args = ["status='pending'", "expires_at > ?"], [time.time()]
    if user["role"] != "admin":
        w.append("user_id=?")
        args.append(user["user_id"])
    if session_id:
        w.append("session_id=?")
        args.append(session_id)
    out = store.rows(f"""SELECT action_id, kind, domain, doctor_id, target_id, preview, created_at, expires_at, session_id, username, role
                         FROM pending_actions WHERE {' AND '.join(w)} ORDER BY created_at DESC LIMIT 50""", args)
    for r in out:
        r["preview"] = json.loads(r["preview"] or "{}")
        r["domain"] = r["domain"] or "doctor"
    return out


def public(a: dict) -> dict:
    return {k: a.get(k) for k in ("action_id", "kind", "domain", "target_id", "doctor_id", "preview", "status", "result", "expires_at", "created_at",
                                  "username", "role")}
