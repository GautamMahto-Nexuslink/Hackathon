"""Doctor management: validation, dependency checks and a confirm-gated pending-action workflow.

Every mutation (manual UI or chatbot) follows the same path:
  propose(kind, payload)  -> validated, stored server-side as a pending action (ID, expiry, record snapshot)
  confirm(action_id)      -> explicit user click only; re-validates the record, executes once in a
                             transaction, exports doctors.csv atomically, audits, invalidates caches
  cancel(action_id)       -> discards it
The language model can only *propose*; it has no tool that confirms. Confirmation is a separate
HTTP call made by a button click in the UI.
"""
from __future__ import annotations

import csv
import json
import os
import re
import sqlite3
import threading
import time
import uuid
from datetime import date
from typing import Any

from . import cache, config
from .hospital import DB_PATH, KDIR, WRITE_LOCK, policies, q, q1, write_connection

PENDING_TTL_SECONDS = 600
STATE_DB = config.DATA_DIR / "app_state.db"
DOCTORS_CSV = KDIR / "doctors.csv"
STATUSES = ["Active", "On Leave", "Inactive", "Retired", "Resigned"]
EMERGENCY = ["Yes - 24x7 (shift-based)", "On-call for emergencies", "No"]
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
_DAY_ALIASES = {d.lower(): d for d in DAYS} | {"monday": "Mon", "tuesday": "Tue", "wednesday": "Wed", "thursday": "Thu", "friday": "Fri",
                                               "saturday": "Sat", "sunday": "Sun", "tues": "Tue", "thur": "Thu", "thurs": "Thu"}
REQUIRED_FOR_ADD = ["doctor_name", "specialization", "department", "qualification", "experience_years", "consultation_fee",
                    "availability_days", "consultation_start_time", "consultation_end_time"]
EDITABLE = ["doctor_name", "gender", "specialization", "department", "qualification", "experience_years", "consultation_fee",
            "operation_fee_range", "availability_days", "consultation_start_time", "consultation_end_time", "evening_consultation",
            "operation_days", "operation_start_time", "operation_end_time", "emergency_availability", "doctor_status"]
LABELS = {"doctor_id": "Doctor ID", "doctor_name": "Doctor name", "gender": "Gender", "specialization": "Specialization", "department": "Department",
          "qualification": "Qualification", "experience_years": "Experience (years)", "consultation_fee": "Consultation fee (₹)",
          "operation_fee_range": "Operation fee range", "availability_days": "OPD days", "consultation_start_time": "OPD start",
          "consultation_end_time": "OPD end", "evening_consultation": "Evening OPD", "operation_days": "Operation days",
          "operation_start_time": "Operation start", "operation_end_time": "Operation end", "emergency_availability": "Emergency availability",
          "doctor_status": "Status", "joining_date": "Joining date", "exit_date": "Exit date", "performs_surgery": "Performs surgery"}
# columns that reference doctors (table, column) - checked before any removal
DOCTOR_REFS = [
    ("patient_index", "primary_doctor_id"), ("medical_history", "doctor_id"), ("admissions", "attending_doctor_id"), ("surgeries", "surgeon_id"),
    ("surgeries", "anesthesiologist_id"), ("medications", "prescribed_by_doctor_id"), ("operation_schedule", "doctor_id"),
    ("operation_schedule", "anesthesiologist_id"), ("lab_reports", "ordered_by_doctor_id"), ("referrals", "from_doctor_id"),
    ("referrals", "to_doctor_id"), ("imaging_reports", "radiologist_id"), ("mortality_records", "attending_doctor_id"),
    ("clinical_notes", "author_doctor_id"),
]
_state_lock = threading.Lock()


# ---------------------------------------------------------------- state DB (pending actions + audit log)
def _state_db() -> sqlite3.Connection:
    c = sqlite3.connect(STATE_DB, timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("""CREATE TABLE IF NOT EXISTS pending_actions (action_id TEXT PRIMARY KEY, kind TEXT, doctor_id TEXT, payload TEXT, before TEXT,
                 preview TEXT, created_at REAL, expires_at REAL, status TEXT, origin TEXT, session_id TEXT, result TEXT, executed_at REAL)""")
    c.execute("""CREATE TABLE IF NOT EXISTS audit_log (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, action_id TEXT, operation TEXT,
                 doctor_id TEXT, origin TEXT, session_id TEXT, result TEXT, details TEXT)""")
    return c


def audit(action_id: str, operation: str, doctor_id: str, origin: str, session_id: str, result: str, details: Any) -> None:
    with _state_lock:
        c = _state_db()
        c.execute("INSERT INTO audit_log (ts, action_id, operation, doctor_id, origin, session_id, result, details) VALUES (?,?,?,?,?,?,?,?)",
                  (time.strftime("%Y-%m-%d %H:%M:%S"), action_id, operation, doctor_id, origin, session_id or "", result,
                   json.dumps(details, ensure_ascii=False, default=str)))
        c.commit()
        c.close()


def audit_entries(limit: int = 100) -> list[dict]:
    with _state_lock:
        c = _state_db()
        rows = [dict(r) for r in c.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,))]
        c.close()
    for r in rows:
        r["details"] = json.loads(r["details"] or "{}")
    return rows


# ---------------------------------------------------------------- normalisation & validation
def departments() -> list[str]:
    return sorted(policies()["general_information"]["departments"])


def _norm_time(v: Any) -> str | None:
    s = str(v or "").strip().lower().replace(".", ":")
    if not s:
        return None
    m = re.match(r"^(\d{1,2})(?::(\d{2}))?\s*(am|pm)?$", s)
    if not m:
        return None
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if ap == "pm" and h < 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    if not (0 <= h <= 23 and 0 <= mi <= 59):
        return None
    return f"{h:02d}:{mi:02d}"


def _norm_days(v: Any) -> list[str] | None:
    if v is None or v == "":
        return []
    if isinstance(v, (list, tuple)):
        parts = [str(x) for x in v]
    else:
        s = str(v).strip().lower()
        m = re.match(r"^(\w+)\s*(?:-|to|–)\s*(\w+)$", s)
        if m and m.group(1)[:3] in _DAY_ALIASES and m.group(2)[:3] in _DAY_ALIASES:
            a, b = DAYS.index(_DAY_ALIASES[m.group(1)[:3]]), DAYS.index(_DAY_ALIASES[m.group(2)[:3]])
            return DAYS[a:b + 1] if a <= b else None
        if s in ("all days", "daily", "everyday", "every day", "all"):
            return DAYS[:]
        parts = re.split(r"[,/;&]|\band\b|\s+", s)
    out = []
    for p in parts:
        p = p.strip().lower()
        if not p:
            continue
        d = _DAY_ALIASES.get(p) or _DAY_ALIASES.get(p[:3])
        if not d:
            return None
        if d not in out:
            out.append(d)
    return sorted(out, key=DAYS.index)


def _match_choice(v: str, options: list[str]) -> str | None:
    s = str(v or "").strip().lower()
    for o in options:
        if s == o.lower():
            return o
    for o in options:
        if s and (o.lower().startswith(s) or s in o.lower()):
            return o
    return None


def _norm_emergency(v: Any) -> str | None:
    s = str(v or "").strip().lower()
    if not s:
        return None
    if "24" in s or "shift" in s:
        return EMERGENCY[0]
    if s in ("yes", "y", "true", "on call", "on-call", "oncall") or "call" in s:
        return EMERGENCY[1]
    if s in ("no", "n", "false", "none"):
        return EMERGENCY[2]
    return _match_choice(s, EMERGENCY)


def normalise(fields: dict) -> tuple[dict, dict]:
    """Coerce user/LLM-provided values into the CSV's formats. Returns (clean, errors)."""
    out, err = {}, {}
    for k, v in (fields or {}).items():
        if k not in EDITABLE or v is None:
            continue
        if isinstance(v, str):
            v = v.strip()
        if k == "doctor_name":
            name = re.sub(r"\s+", " ", str(v)).strip()
            name = re.sub(r"^(dr\.?|doctor)\s+", "", name, flags=re.I)
            if not re.match(r"^[A-Za-z][A-Za-z .'-]{1,60}$", name) or len(name.split()) < 2:
                err[k] = "Enter the doctor's first and last name (letters only)."
            else:
                out[k] = "Dr. " + " ".join(w[:1].upper() + w[1:] for w in name.split())
        elif k == "gender":
            g = _match_choice(v, ["Male", "Female", "Other"])
            if v and not g:
                err[k] = "Gender must be Male, Female or Other."
            elif g:
                out[k] = g
        elif k == "department":
            d = _match_choice(v, departments())
            if not d:
                err[k] = f"Unknown department. Choose one of: {', '.join(departments())}."
            else:
                out[k] = d
        elif k in ("specialization", "qualification"):
            if not v or len(str(v)) > 120:
                err[k] = f"{LABELS[k]} is required (max 120 characters)."
            else:
                out[k] = str(v)
        elif k == "experience_years":
            try:
                n = int(float(v))
                assert 0 <= n <= 60
                out[k] = str(n)
            except (ValueError, AssertionError):
                err[k] = "Experience must be a whole number of years between 0 and 60."
        elif k == "consultation_fee":
            try:
                n = int(float(str(v).replace("₹", "").replace(",", "")))
                assert 0 <= n <= 20000
                out[k] = str(n)
            except (ValueError, AssertionError):
                err[k] = "Consultation fee must be a number between 0 and 20,000 (INR)."
        elif k in ("availability_days", "operation_days"):
            days = _norm_days(v)
            if days is None:
                err[k] = "Days must be weekday names, e.g. 'Mon, Wed, Fri' or 'Mon-Sat'."
            elif k == "availability_days" and not days:
                err[k] = "At least one OPD day is required."
            else:
                out[k] = ", ".join(days)
        elif k in ("consultation_start_time", "consultation_end_time", "operation_start_time", "operation_end_time"):
            if v == "" and k.startswith("operation"):
                out[k] = ""
                continue
            t = _norm_time(v)
            if not t:
                err[k] = "Use a 24-hour time like 09:30 (or 9:30 am)."
            else:
                out[k] = t
        elif k == "evening_consultation":
            if not v:
                out[k] = ""
            else:
                m = re.match(r"^\s*([\d:apm .]+?)\s*(?:-|to|–)\s*([\d:apm .]+)\s*$", str(v), re.I)
                a, b = (_norm_time(m.group(1)), _norm_time(m.group(2))) if m else (None, None)
                if not (a and b and a < b):
                    err[k] = "Evening OPD must look like 17:00-19:00."
                else:
                    out[k] = f"{a}-{b}"
        elif k == "operation_fee_range":
            out[k] = str(v)[:60]
        elif k == "emergency_availability":
            e = _norm_emergency(v)
            if not e:
                err[k] = f"Emergency availability must be one of: {', '.join(EMERGENCY)}."
            else:
                out[k] = e
        elif k == "doctor_status":
            st = _match_choice(v, STATUSES)
            if not st:
                err[k] = f"Status must be one of: {', '.join(STATUSES)}."
            else:
                out[k] = st
    return out, err


def check_record(rec: dict) -> dict:
    """Cross-field rules on a full record."""
    err = {}
    if rec.get("consultation_start_time") and rec.get("consultation_end_time") and rec["consultation_start_time"] >= rec["consultation_end_time"]:
        err["consultation_end_time"] = "OPD end time must be after the start time."
    od = rec.get("operation_days") or ""
    os_, oe = rec.get("operation_start_time") or "", rec.get("operation_end_time") or ""
    if od:
        if not os_ or not oe:
            err["operation_start_time"] = "Operation days need operation start and end times."
        elif os_ >= oe:
            err["operation_end_time"] = "Operation end time must be after the start time."
        overlap = set(od.split(", ")) & set((rec.get("availability_days") or "").split(", "))
        if overlap and os_ and oe and rec.get("consultation_start_time") and not (
                oe <= rec["consultation_start_time"] or os_ >= rec["consultation_end_time"]):
            err["operation_days"] = f"Operation hours overlap OPD hours on {', '.join(sorted(overlap, key=DAYS.index))}."
    elif os_ or oe:
        err["operation_days"] = "Operation times were given without any operation days."
    return err


# ---------------------------------------------------------------- lookup & dependencies
def get_doctor(doctor_id: str) -> dict | None:
    r = q("SELECT * FROM doctors WHERE doctor_id=?", (doctor_id,))
    return r[0] if r else None


def resolve_doctor(ref: str) -> dict:
    """ID or (partial) name -> {'doctor': row} or {'matches': [...]} or {'error': ...}."""
    ref = (ref or "").strip()
    if not ref:
        return {"error": "Doctor name or ID is required."}
    m = re.search(r"(?i)doc\s*-?\s*0*(\d{1,4})", ref)
    if m:
        d = get_doctor(f"DOC{int(m.group(1)):04d}")
        return {"doctor": d} if d else {"error": f"No doctor with ID DOC{int(m.group(1)):04d}."}
    name = re.sub(r"^(dr\.?|doctor)\s+", "", ref, flags=re.I).strip()
    rows = q("SELECT * FROM doctors WHERE doctor_name LIKE ? ORDER BY doctor_status='Active' DESC, doctor_id", (f"%{name}%",))
    if not rows:
        parts = name.split()
        if parts:
            rows = q("SELECT * FROM doctors WHERE doctor_name LIKE ? AND doctor_name LIKE ?", (f"%{parts[0]}%", f"%{parts[-1]}%"))
    if not rows:
        return {"error": f"No doctor found matching '{ref}'."}
    if len(rows) > 1:
        return {"matches": [{k: r[k] for k in ("doctor_id", "doctor_name", "department", "specialization", "doctor_status")} for r in rows[:10]]}
    return {"doctor": rows[0]}


def dependencies(doctor_id: str) -> dict:
    refs = {}
    for t, c in DOCTOR_REFS:
        try:
            n = q1(f"SELECT COUNT(*) FROM {t} WHERE {c}=?", (doctor_id,))
        except sqlite3.OperationalError:
            continue
        if n:
            refs[f"{t}.{c}"] = n
    future = q("""SELECT schedule_id, operation_date, operation_type, schedule_status FROM operation_schedule
                  WHERE (doctor_id=? OR anesthesiologist_id=?) AND record_type='Future' AND schedule_status IN ('Scheduled','Emergency Slot (Reserved)')
                  ORDER BY operation_date""", (doctor_id, doctor_id))
    primary_active = q1("SELECT COUNT(*) FROM patient_index WHERE primary_doctor_id=? AND patient_status='Active'", (doctor_id,))
    return {"total_references": sum(refs.values()), "references": refs, "future_operations": future,
            "active_patients_with_this_primary_doctor": primary_active}


def _next_doctor_id(con: sqlite3.Connection) -> str:
    n = con.execute("SELECT MAX(CAST(substr(doctor_id, 4) AS INTEGER)) FROM doctors").fetchone()[0] or 0
    return f"DOC{n + 1:04d}"


def _preview_rows(rec: dict) -> list[dict]:
    return [{"field": k, "label": LABELS.get(k, k), "value": rec.get(k, "")} for k in LABELS if rec.get(k) not in (None, "")]


# ---------------------------------------------------------------- propose
def _store_pending(kind: str, doctor_id: str, payload: dict, before: dict | None, preview: dict, origin: str, session_id: str) -> dict:
    aid = "ACT-" + uuid.uuid4().hex[:10].upper()
    now = time.time()
    with _state_lock:
        c = _state_db()
        c.execute("INSERT INTO pending_actions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (aid, kind, doctor_id or "", json.dumps(payload), json.dumps(before) if before else "", json.dumps(preview, ensure_ascii=False),
                   now, now + PENDING_TTL_SECONDS, "pending", origin, session_id or "", "", None))
        c.commit()
        c.close()
    return {"ok": True, "action_id": aid, "kind": kind, "status": "pending", "expires_in_seconds": PENDING_TTL_SECONDS, **preview}


def propose_add(fields: dict, origin: str = "ui", session_id: str = "") -> dict:
    clean, err = normalise(fields)
    rec = {"gender": "Not specified", "operation_fee_range": "Not applicable", "evening_consultation": "", "operation_days": "",
           "operation_start_time": "", "operation_end_time": "", "emergency_availability": "No", "doctor_status": "Active"} | clean
    missing = [f for f in REQUIRED_FOR_ADD if not rec.get(f)]
    err |= check_record(rec)
    if rec.get("doctor_name") and rec.get("department"):
        dup = q("SELECT doctor_id, doctor_name, department, doctor_status FROM doctors WHERE lower(doctor_name)=lower(?) AND department=?",
                (rec["doctor_name"], rec["department"]))
        if dup:
            err["doctor_name"] = f"{dup[0]['doctor_name']} already exists in {dup[0]['department']} as {dup[0]['doctor_id']} ({dup[0]['doctor_status']})."
    if missing or err:
        return {"ok": False, "kind": "add", "missing_fields": [{"field": f, "label": LABELS[f]} for f in missing], "errors": err,
                "collected": _preview_rows(rec), "allowed_departments": departments() if "department" in err or "department" in missing else None}
    rec["performs_surgery"] = "Yes" if rec.get("operation_days") else "No"
    rec["joining_date"] = date.today().isoformat()
    rec["exit_date"] = ""
    next_id = q1("SELECT MAX(CAST(substr(doctor_id, 4) AS INTEGER)) FROM doctors") or 0
    preview = {"title": "Confirm doctor addition", "summary": f"Add {rec['doctor_name']} ({rec['specialization']}, {rec['department']})",
               "fields": _preview_rows(rec), "note": f"Doctor ID will be assigned on confirmation (next available: DOC{next_id + 1:04d})."}
    return _store_pending("add", "", rec, None, preview, origin, session_id)


def propose_update(doctor_ref: str, changes: dict, origin: str = "ui", session_id: str = "") -> dict:
    r = resolve_doctor(doctor_ref)
    if "doctor" not in r:
        return {"ok": False, "kind": "update", **r}
    cur = r["doctor"]
    clean, err = normalise(changes)
    merged = dict(cur) | clean
    if merged.get("operation_days") == "":
        merged["operation_start_time"] = merged["operation_end_time"] = ""
    err |= {k: v for k, v in check_record(merged).items() if k in clean or k.startswith("operation") or k.startswith("consultation")}
    diff = [{"field": k, "label": LABELS.get(k, k), "old": cur.get(k, ""), "new": v} for k, v in clean.items() if str(cur.get(k, "")) != str(v)]
    if err:
        return {"ok": False, "kind": "update", "doctor_id": cur["doctor_id"], "errors": err}
    if not diff:
        return {"ok": False, "kind": "update", "doctor_id": cur["doctor_id"], "errors": {"_": "No changes: the new values equal the current ones."}}
    if any(d["field"] == "doctor_status" and d["new"] in ("Inactive", "Retired", "Resigned") for d in diff):
        merged["exit_date"] = merged.get("exit_date") or date.today().isoformat()
    merged["performs_surgery"] = "Yes" if merged.get("operation_days") else "No"
    payload = {k: merged[k] for k in merged if k != "doctor_id"}
    preview = {"title": "Confirm doctor update", "summary": f"Update {cur['doctor_name']} ({cur['doctor_id']})", "doctor_id": cur["doctor_id"],
               "doctor": _preview_rows(cur), "changes": diff}
    return _store_pending("update", cur["doctor_id"], payload, cur, preview, origin, session_id)


def propose_remove(doctor_ref: str, mode: str = "auto", origin: str = "ui", session_id: str = "") -> dict:
    """mode: auto (delete only if no references, else deactivate) | deactivate | delete."""
    r = resolve_doctor(doctor_ref)
    if "doctor" not in r:
        return {"ok": False, "kind": "remove", **r}
    cur = r["doctor"]
    dep = dependencies(cur["doctor_id"])
    has_refs = dep["total_references"] > 0
    if mode == "delete" and has_refs:
        return {"ok": False, "kind": "delete", "doctor_id": cur["doctor_id"], "dependencies": dep,
                "errors": {"_": f"{cur['doctor_name']} is referenced by {dep['total_references']} historical records, so permanent deletion would break "
                                "patient history. Deactivation is allowed instead."}}
    kind = "delete" if (mode in ("auto", "delete") and not has_refs) else "deactivate"
    if kind == "deactivate" and cur["doctor_status"] == "Inactive":
        return {"ok": False, "kind": kind, "doctor_id": cur["doctor_id"], "errors": {"_": f"{cur['doctor_name']} is already inactive."}}
    impact = []
    if kind == "deactivate":
        impact.append(f"Status changes {cur['doctor_status']} → Inactive and exit date is set to today. The doctor disappears from active lists, "
                      f"OPD and operation searches.")
        impact.append(f"All {dep['total_references']} historical records (visits, prescriptions, surgeries, ...) stay unchanged and keep pointing to {cur['doctor_id']}.")
        if dep["active_patients_with_this_primary_doctor"]:
            impact.append(f"{dep['active_patients_with_this_primary_doctor']} active patients have this primary doctor; reassign them separately.")
        if dep["future_operations"]:
            impact.append(f"{len(dep['future_operations'])} upcoming operation-theatre bookings need a new surgeon/anaesthetist.")
    else:
        impact.append("The doctor has no references in any patient, encounter, prescription, surgery or schedule record, so the record can be "
                      "permanently deleted without breaking any relationship.")
    preview = {"title": "Confirm doctor deactivation" if kind == "deactivate" else "Confirm permanent deletion",
               "summary": f"{'Deactivate' if kind == 'deactivate' else 'Delete'} {cur['doctor_name']} ({cur['doctor_id']})",
               "doctor_id": cur["doctor_id"], "doctor": _preview_rows(cur), "dependencies": dep, "impact": impact}
    return _store_pending(kind, cur["doctor_id"], {}, cur, preview, origin, session_id)


# ---------------------------------------------------------------- confirm / cancel
def _export_csv(con: sqlite3.Connection) -> str:
    with open(DOCTORS_CSV, encoding="utf-8") as fh:
        header = next(csv.reader(fh))
    rows = con.execute(f"SELECT {', '.join(header)} FROM doctors ORDER BY doctor_id").fetchall()
    tmp = DOCTORS_CSV.with_suffix(".csv.tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")     # same line endings as the generated dataset
        w.writerow(header)
        w.writerows([list(r) for r in rows])
    return str(tmp)


def get_action(action_id: str) -> dict | None:
    with _state_lock:
        c = _state_db()
        r = c.execute("SELECT * FROM pending_actions WHERE action_id=?", (action_id,)).fetchone()
        c.close()
    if not r:
        return None
    d = dict(r)
    d["preview"] = json.loads(d["preview"] or "{}")
    d["result"] = json.loads(d["result"]) if d["result"] else None
    return d


def _set_status(action_id: str, status: str, result: Any = None) -> None:
    with _state_lock:
        c = _state_db()
        c.execute("UPDATE pending_actions SET status=?, result=?, executed_at=? WHERE action_id=?",
                  (status, json.dumps(result, ensure_ascii=False, default=str) if result is not None else "", time.time(), action_id))
        c.commit()
        c.close()


def confirm(action_id: str, origin: str = "ui") -> dict:
    with WRITE_LOCK:                                    # one execution at a time; also prevents double clicks racing
        a = get_action(action_id)
        if not a:
            return {"ok": False, "error": "Unknown action ID."}
        if a["status"] == "executed":
            return {"ok": True, "already_executed": True, "result": a["result"]}
        if a["status"] != "pending":
            return {"ok": False, "error": f"This action is {a['status']} and can no longer be confirmed."}
        if time.time() > a["expires_at"]:
            _set_status(action_id, "expired")
            audit(action_id, a["kind"], a["doctor_id"], origin, a["session_id"], "expired", {})
            return {"ok": False, "error": "This confirmation expired (10 minutes). Please submit the change again."}
        payload, before = json.loads(a["payload"] or "{}"), json.loads(a["before"]) if a["before"] else None
        con = write_connection()
        tmp_csv = None
        try:
            con.execute("BEGIN IMMEDIATE")
            if a["kind"] == "add":
                dup = con.execute("SELECT doctor_id FROM doctors WHERE lower(doctor_name)=lower(?) AND department=?",
                                  (payload["doctor_name"], payload["department"])).fetchone()
                if dup:
                    raise ValueError(f"A doctor with this name already exists in {payload['department']} ({dup[0]}).")
                did = _next_doctor_id(con)
                rec = {"doctor_id": did} | payload
                cols = [r[1] for r in con.execute("PRAGMA table_info(doctors)")]
                con.execute(f"INSERT INTO doctors ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", [rec.get(c, "") for c in cols])
                result = {"operation": "added", "doctor_id": did, "doctor_name": rec["doctor_name"]}
            else:
                did = a["doctor_id"]
                row = con.execute("SELECT * FROM doctors WHERE doctor_id=?", (did,)).fetchone()
                if not row:
                    raise ValueError(f"{did} no longer exists.")
                if dict(row) != before:
                    raise ValueError("The doctor record was changed by someone else after this request was prepared. Please review it again.")
                if a["kind"] == "update":
                    sets = [k for k in payload if k in row.keys()]
                    con.execute(f"UPDATE doctors SET {', '.join(k + '=?' for k in sets)} WHERE doctor_id=?", [payload[k] for k in sets] + [did])
                    result = {"operation": "updated", "doctor_id": did, "doctor_name": payload.get("doctor_name", before["doctor_name"]),
                              "changes": a["preview"].get("changes")}
                elif a["kind"] == "deactivate":
                    con.execute("UPDATE doctors SET doctor_status='Inactive', exit_date=? WHERE doctor_id=?", (date.today().isoformat(), did))
                    result = {"operation": "deactivated", "doctor_id": did, "doctor_name": before["doctor_name"]}
                elif a["kind"] == "delete":
                    if dependencies(did)["total_references"]:
                        raise ValueError("The doctor now has historical references; permanent deletion is no longer safe. Deactivate instead.")
                    con.execute("DELETE FROM doctors WHERE doctor_id=?", (did,))
                    result = {"operation": "deleted", "doctor_id": did, "doctor_name": before["doctor_name"]}
                else:
                    raise ValueError(f"Unknown action kind {a['kind']}")
            tmp_csv = _export_csv(con)                 # write the CSV from the uncommitted transaction view
            con.commit()
            os.replace(tmp_csv, DOCTORS_CSV)           # atomic swap: doctors.csv always matches the DB
        except Exception as e:  # noqa: BLE001
            con.rollback()
            if tmp_csv and os.path.exists(tmp_csv):
                os.remove(tmp_csv)
            audit(action_id, a["kind"], a["doctor_id"], origin, a["session_id"], "failed", {"error": str(e)})
            return {"ok": False, "error": str(e)}
        finally:
            con.close()
        _set_status(action_id, "executed", result)
        cache.invalidate()
        audit(action_id, a["kind"], result["doctor_id"], origin, a["session_id"], "success",
              {"payload": payload if a["kind"] in ("add", "update") else {}, "before": before, "preview": a["preview"].get("summary")})
        return {"ok": True, "result": result}


def cancel(action_id: str, origin: str = "ui") -> dict:
    a = get_action(action_id)
    if not a:
        return {"ok": False, "error": "Unknown action ID."}
    if a["status"] != "pending":
        return {"ok": False, "error": f"This action is already {a['status']}."}
    _set_status(action_id, "cancelled")
    audit(action_id, a["kind"], a["doctor_id"], origin, a["session_id"], "cancelled", {})
    return {"ok": True, "status": "cancelled"}


def list_pending(session_id: str | None = None) -> list[dict]:
    with _state_lock:
        c = _state_db()
        rows = [dict(r) for r in c.execute("SELECT action_id, kind, doctor_id, preview, created_at, expires_at, session_id FROM pending_actions "
                                           "WHERE status='pending' AND expires_at > ? ORDER BY created_at DESC", (time.time(),))]
        c.close()
    out = []
    for r in rows:
        if session_id and r["session_id"] != session_id:
            continue
        r["preview"] = json.loads(r["preview"] or "{}")
        out.append(r)
    return out


def form_options() -> dict:
    specs = [r["specialization"] for r in q("SELECT DISTINCT specialization FROM doctors ORDER BY 1")]
    return {"departments": departments(), "statuses": STATUSES, "emergency": EMERGENCY, "days": DAYS, "specializations": specs,
            "genders": ["Male", "Female", "Other"], "required": REQUIRED_FOR_ADD, "labels": LABELS}
