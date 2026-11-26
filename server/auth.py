"""Authentication, sessions and role-based access control (RBAC).

* Passwords: scrypt (hashlib, per-user random salt). Plaintext passwords are never stored or logged.
* Sessions: random 256-bit token in an HttpOnly, SameSite=Strict cookie; only its SHA-256 is stored server-side,
  with an absolute expiry and an idle timeout. The user and role are always resolved from this server-side
  session - never from anything the browser sends.
* Login failures: generic error message; 5 failures lock the account for 10 minutes.
* Roles: admin (Super Admin), doctor, receptionist. Permissions are strings; a role's set can be extended per user
  by the Super Admin (users.extra_permissions).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from typing import Any, Callable

from fastapi import HTTPException, Request, WebSocket

from . import config, store

log = logging.getLogger("aarogya.auth")
COOKIE = "as_session"
MAX_FAILURES = 5
LOCK_SECONDS = 600
ROLES = {"admin": "Super Admin", "doctor": "Doctor", "receptionist": "Receptionist"}

# ---------------------------------------------------------------- permissions
PERMISSIONS: dict[str, str] = {
    "dashboard.hospital": "Hospital-wide dashboard", "analytics.view": "Hospital analytics", "operations.view": "Hospital operations",
    "assistant.full": "AI assistant with full hospital data access", "assistant.doctor": "AI assistant limited to own patients and schedule",
    "registration.assistant": "AI patient registration assistant",
    "patients.view_all": "View every patient's complete record", "patients.view_basic": "Search patients and view basic identity/contact details",
    "patients.view_authorized": "View complete records of authorised (own) patients", "patients.create": "Register new patients",
    "patients.update_demographics": "Update all patient demographic fields", "patients.update_contact": "Update patient contact details only",
    "patients.manage_status": "Change patient status", "patients.export": "Export patient lists",
    "doctors.view": "Doctor directory", "doctors.manage": "Add, update, deactivate doctors", "doctors.approve": "Approve doctor registrations",
    "users.manage": "Manage user accounts, roles and permissions", "audit.view_all": "View all audit logs", "audit.view_own": "View own activity",
    "appointments.view_all": "View all appointments", "appointments.view_own": "View own (doctor) appointments", "appointments.book": "Book appointments",
    "appointments.manage_all": "Reschedule, cancel, reassign any appointment", "appointments.arrival": "Confirm patient arrival",
    "appointments.update_own": "Update status of own appointments", "appointments.cancel": "Cancel appointments (subject to policy)",
    "clinical.write": "Create consultation notes, diagnoses, prescriptions, lab requests, referrals",
    "availability.view": "View doctor availability", "availability.manage_own": "Manage own availability and leave",
    "availability.manage_all": "Manage any doctor's availability", "settings.manage": "Hospital settings",
}
ROLE_PERMISSIONS: dict[str, set[str]] = {
    "admin": set(PERMISSIONS),
    "doctor": {"assistant.doctor", "patients.view_authorized", "doctors.view", "audit.view_own", "appointments.view_own", "appointments.update_own",
               "appointments.book", "clinical.write", "availability.view", "availability.manage_own"},
    "receptionist": {"registration.assistant", "patients.view_basic", "patients.create", "patients.update_contact", "doctors.view", "audit.view_own",
                     "appointments.view_all", "appointments.book", "appointments.arrival", "appointments.cancel", "availability.view"},
}
GRANTABLE = sorted(set(PERMISSIONS) - {"users.manage", "settings.manage"})   # extra permissions an admin may grant


def permissions(user: dict) -> set[str]:
    base = set(ROLE_PERMISSIONS.get(user.get("role", ""), set()))
    try:
        extra = set(json.loads(user.get("extra_permissions") or "[]")) & set(GRANTABLE)
    except (json.JSONDecodeError, TypeError):
        extra = set()
    if user.get("status") != "active":            # pending doctors: no data access until approved
        return set()
    return base | extra


def has(user: dict | None, perm: str) -> bool:
    return bool(user) and perm in permissions(user)


# ---------------------------------------------------------------- passwords
def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    n, r, p = 2 ** 14, 8, 1
    dk = hashlib.scrypt(pw.encode(), salt=salt, n=n, r=r, p=p, dklen=32)
    return f"scrypt${n}${r}${p}${salt.hex()}${dk.hex()}"


def verify_password(pw: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt, dk = stored.split("$")
        assert algo == "scrypt"
        got = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=len(bytes.fromhex(dk)))
        return hmac.compare_digest(got, bytes.fromhex(dk))
    except Exception:  # noqa: BLE001
        return False


_DUMMY_HASH = hash_password(secrets.token_hex(8))       # equalises timing for unknown usernames


def password_problems(pw: str, user: dict | None = None) -> list[str]:
    probs = []
    if len(pw) < 8:
        probs.append("at least 8 characters")
    if not re.search(r"[A-Za-z]", pw) or not re.search(r"\d", pw):
        probs.append("both letters and numbers")
    if pw in (config.INITIAL_ADMIN_PASSWORD, config.DEFAULT_DOCTOR_PASSWORD, "password", "12345678"):
        probs.append("not a default or common password")
    if user and pw.lower() in {(user.get("username") or "").lower(), (user.get("email") or "").lower()}:
        probs.append("different from your username")
    return probs


EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
GMAIL_RE = re.compile(r"^[A-Za-z0-9.+_-]+@(gmail|googlemail)\.com$", re.I)


def valid_email(e: str) -> bool:
    return bool(EMAIL_RE.match(e or ""))


def is_gmail(e: str) -> bool:
    return bool(GMAIL_RE.match(e or ""))


# ---------------------------------------------------------------- users
PUBLIC_FIELDS = ("user_id", "username", "email", "full_name", "mobile", "role", "doctor_id", "status", "email_verified", "must_change_password",
                 "created_at", "created_by", "approved_by", "approved_at", "last_login_at", "demo_account")


def public(user: dict) -> dict:
    out = {k: user.get(k) for k in PUBLIC_FIELDS}
    out["role_label"] = ROLES.get(user.get("role"), user.get("role"))
    out["permissions"] = sorted(permissions(user))
    try:
        out["extra_permissions"] = json.loads(user.get("extra_permissions") or "[]")
    except json.JSONDecodeError:
        out["extra_permissions"] = []
    try:
        reg = json.loads(user.get("registration") or "{}")
    except json.JSONDecodeError:
        reg = {}
    if reg:
        out["registration"] = reg
    return out


def get_user(user_id: str) -> dict | None:
    return store.row("SELECT * FROM users WHERE user_id=?", (user_id,))


def find_user(identifier: str) -> dict | None:
    s = (identifier or "").strip()
    if not s:
        return None
    return store.row("SELECT * FROM users WHERE username=? OR (email IS NOT NULL AND email != '' AND email=?)", (s, s))


def seed() -> dict:
    """Create the initial Super Admin (from ADMIN_USERNAME / ADMIN_PASSWORD, default admin / 12345) and demo logins for
    the dataset's doctors (doctorID@example.com, password DEFAULT_DOCTOR_PASSWORD, change required at first login).
    Idempotent: existing accounts are never modified."""
    store.init()
    created = {"admin": 0, "doctors": 0}
    with store.tx() as c:
        if not c.execute("SELECT 1 FROM users WHERE role='admin'").fetchone():
            c.execute("""INSERT INTO users (user_id, username, email, full_name, role, status, email_verified, password_hash, must_change_password,
                         created_at, created_by, demo_account) VALUES (?,?,?,?,?,?,?,?,?,?,?,1)""",
                      (store.next_id(c, "users", "user_id", "USR", 4), config.INITIAL_ADMIN_USERNAME, "", "Super Administrator", "admin", "active", 1,
                       hash_password(config.INITIAL_ADMIN_PASSWORD), 1 if config.ADMIN_FORCE_PASSWORD_CHANGE else 0, store.now_str(), "system"))
            created["admin"] = 1
    if config.SEED_DOCTOR_ACCOUNTS:
        from .hospital import q, status
        if status()["ready"]:
            have = {r["doctor_id"] for r in store.rows("SELECT doctor_id FROM users WHERE doctor_id IS NOT NULL AND doctor_id != ''")}
            docs = [d for d in q("SELECT doctor_id, doctor_name, doctor_status FROM doctors ORDER BY doctor_id") if d["doctor_id"] not in have]
            if docs:
                pw_hash = None
                with store.tx() as c:
                    for d in docs:
                        email = f"{d['doctor_id'].lower()}@example.com"
                        if c.execute("SELECT 1 FROM users WHERE username=? OR email=?", (email, email)).fetchone():
                            continue
                        pw_hash = hash_password(config.DEFAULT_DOCTOR_PASSWORD)   # unique salt per account
                        c.execute("""INSERT INTO users (user_id, username, email, full_name, role, doctor_id, status, email_verified, password_hash,
                                     must_change_password, created_at, created_by, demo_account) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1)""",
                                  (store.next_id(c, "users", "user_id", "USR", 4), email, email, d["doctor_name"], "doctor", d["doctor_id"],
                                   "active" if d["doctor_status"] in ("Active", "On Leave") else "inactive", 0, pw_hash, 1, store.now_str(), "system"))
                        created["doctors"] += 1
    if any(created.values()):
        log.info("seeded accounts: %s", created)
    return created


# ---------------------------------------------------------------- login / sessions
def _hash_token(t: str) -> str:
    return hashlib.sha256(t.encode()).hexdigest()


def login(identifier: str, password: str, ip: str = "", ua: str = "") -> tuple[dict | None, str | None, str]:
    """Returns (user, token, error)."""
    u = find_user(identifier)
    if not u:
        verify_password(password or "", _DUMMY_HASH)
        store.audit("login", "failed", {"identifier": (identifier or "")[:80], "reason": "unknown user"}, domain="auth", origin=ip)
        return None, None, "Invalid username or password."
    if u["locked_until"] and u["locked_until"] > time.time():
        mins = int((u["locked_until"] - time.time()) // 60) + 1
        return None, None, f"Too many failed attempts. Try again in {mins} minute(s)."
    if not verify_password(password or "", u["password_hash"]):
        fails = (u["failed_attempts"] or 0) + 1
        locked = time.time() + LOCK_SECONDS if fails >= MAX_FAILURES else 0
        store.execute("UPDATE users SET failed_attempts=?, locked_until=? WHERE user_id=?", (0 if locked else fails, locked, u["user_id"]))
        store.audit("login", "failed", {"reason": "wrong password", "locked": bool(locked)}, user=u, domain="auth", target_id=u["user_id"], origin=ip)
        return None, None, ("Too many failed attempts. The account is locked for 10 minutes." if locked else "Invalid username or password.")
    if u["status"] in ("inactive", "rejected"):
        store.audit("login", "denied", {"reason": f"account {u['status']}"}, user=u, domain="auth", target_id=u["user_id"], origin=ip)
        return None, None, "This account is deactivated. Contact the hospital administrator."
    token = secrets.token_urlsafe(32)
    now = time.time()
    with store.tx() as c:
        c.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
        c.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?)", (_hash_token(token), u["user_id"], now, now, now + config.SESSION_HOURS * 3600, ip, ua[:200]))
        c.execute("UPDATE users SET failed_attempts=0, locked_until=0, last_login_at=? WHERE user_id=?", (store.now_str(), u["user_id"]))
        store.audit("login", "success", {}, user=u, domain="auth", target_id=u["user_id"], origin=ip, c=c)
    return get_user(u["user_id"]), token, ""


def logout(token: str | None) -> None:
    if token:
        store.execute("DELETE FROM sessions WHERE token_hash=?", (_hash_token(token),))


def user_from_token(token: str | None) -> dict | None:
    if not token:
        return None
    s = store.row("SELECT * FROM sessions WHERE token_hash=?", (_hash_token(token),))
    now = time.time()
    if not s:
        return None
    if s["expires_at"] < now or now - s["last_seen"] > config.SESSION_IDLE_MINUTES * 60:
        store.execute("DELETE FROM sessions WHERE token_hash=?", (s["token_hash"],))
        return None
    u = get_user(s["user_id"])
    if not u or u["status"] in ("inactive", "rejected"):
        return None
    if now - s["last_seen"] > 60:                     # sliding idle timeout, written at most once a minute
        store.execute("UPDATE sessions SET last_seen=? WHERE token_hash=?", (now, s["token_hash"]))
    return u


def end_sessions(user_id: str, keep_token: str | None = None) -> None:
    if keep_token:
        store.execute("DELETE FROM sessions WHERE user_id=? AND token_hash != ?", (user_id, _hash_token(keep_token)))
    else:
        store.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))


def change_password(user: dict, current: str, new: str, token: str | None) -> dict:
    if not verify_password(current or "", user["password_hash"]):
        store.audit("password_change", "failed", {"reason": "wrong current password"}, user=user, domain="auth", target_id=user["user_id"])
        return {"ok": False, "error": "The current password is incorrect."}
    probs = password_problems(new or "", user)
    if probs:
        return {"ok": False, "error": "The new password needs " + ", ".join(probs) + "."}
    if verify_password(new, user["password_hash"]):
        return {"ok": False, "error": "The new password must be different from the current one."}
    with store.tx() as c:
        c.execute("UPDATE users SET password_hash=?, must_change_password=0, password_changed_at=? WHERE user_id=?",
                  (hash_password(new), store.now_str(), user["user_id"]))
        store.audit("password_change", "success", {}, user=user, domain="auth", target_id=user["user_id"], c=c)
    end_sessions(user["user_id"], keep_token=token)        # sign out other devices
    return {"ok": True}


def request_reset(identifier: str) -> dict:
    """Self-service reset request. No e-mail service is configured, so the request is routed to the Super Admin, who verifies
    the person and issues a temporary password (change required at next login). The response never reveals whether the account exists."""
    u = find_user(identifier)
    if u and u["status"] != "rejected":
        with store.tx() as c:
            rid = "RST-" + secrets.token_hex(4).upper()
            c.execute("INSERT INTO password_resets VALUES (?,?,?,?,?,?)", (rid, u["user_id"], store.now_str(), "open", "", ""))
            store.notify(store.users_with_role("admin", c), "reset", f"Password reset requested: {u['full_name'] or u['username']}",
                         f"{ROLES.get(u['role'])} {u['username']} - verify identity, then issue a temporary password.", "#/users", c=c)
            store.audit("password_reset_request", "open", {"reset_id": rid}, user=u, domain="auth", target_id=u["user_id"], c=c)
    return {"ok": True, "message": "If the account exists, the hospital administrator has been notified. They will verify your identity and "
                                   "give you a temporary password (no e-mail service is configured for this installation)."}


# ---------------------------------------------------------------- FastAPI helpers
def token_of(request: Request | WebSocket) -> str | None:
    return request.cookies.get(COOKIE)


def current_user(request: Request) -> dict:
    u = user_from_token(token_of(request))
    if not u:
        raise HTTPException(401, "Please sign in.")
    request.state.user = u
    return u


def require(*perms: str, any_of: bool = False) -> Callable[[Request], dict]:
    """Dependency: signed-in user holding all (or any_of) the given permissions."""
    def dep(request: Request) -> dict:
        u = current_user(request)
        if u["status"] == "pending_approval":
            raise HTTPException(403, "Your account is awaiting Super Admin approval.")
        if u["must_change_password"] and not request.url.path.startswith("/api/auth/"):
            raise HTTPException(403, "Please change your temporary password first.")
        ok = (any(has(u, p) for p in perms) if any_of else all(has(u, p) for p in perms)) if perms else u["status"] == "active"
        if not ok:
            store.audit("access_denied", "denied", {"path": request.url.path, "method": request.method, "needed": list(perms)}, user=u, domain="security")
            raise HTTPException(403, "You do not have permission for this action.")
        return u
    return dep


def set_cookie(resp: Any, token: str, secure: bool) -> None:
    resp.set_cookie(COOKIE, token, max_age=int(config.SESSION_HOURS * 3600), httponly=True, samesite="strict", secure=secure, path="/")


def clear_cookie(resp: Any) -> None:
    resp.delete_cookie(COOKIE, path="/")
