"""User accounts: doctor self-registration and approval, receptionist accounts, roles/permissions, password resets, settings.

All account changes made by the Super Admin go through the same confirm-before-write workflow (server/actions.py).
Doctor self-registration is public: it is validated, shown back for review, and saved only after the applicant
confirms with a one-time claim code returned by the server; the account then waits for Super Admin approval.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import string
import time

from . import actions, auth, config, doctor_admin as da, store
from .hospital import q

REG_FIELDS = ["full_name", "email", "mobile", "specialization", "department", "qualification", "experience_years", "registration_number",
              "consultation_fee", "availability_days", "consultation_start_time", "consultation_end_time", "emergency_availability", "gender"]
REG_LABELS = {"full_name": "Full name", "email": "Gmail address", "mobile": "Mobile number", "specialization": "Specialization", "department": "Department",
              "qualification": "Qualification", "experience_years": "Experience (years)", "registration_number": "Medical registration no.",
              "consultation_fee": "Consultation fee (₹)", "availability_days": "Availability days", "consultation_start_time": "Consultation start",
              "consultation_end_time": "Consultation end", "emergency_availability": "Emergency availability", "gender": "Gender"}


def _temp_password() -> str:
    alphabet = string.ascii_letters + string.digits
    while True:
        p = "".join(secrets.choice(alphabet) for _ in range(10))
        if any(c.isdigit() for c in p) and any(c.isalpha() for c in p):
            return p


def _email_taken(email: str, except_user: str = "") -> bool:
    return bool(store.row("SELECT 1 FROM users WHERE (email=? OR username=?) AND user_id != ?", (email, email, except_user)))


def _mobile(v: str) -> str | None:
    from .registration import norm_phone
    return norm_phone(v)


# ---------------------------------------------------------------- doctor self-registration (public)
def validate_doctor_registration(data: dict) -> tuple[dict, dict, dict]:
    """Returns (doctor_fields for doctors.csv, account fields, errors)."""
    err: dict[str, str] = {}
    email = (data.get("email") or "").strip().lower()
    if not auth.valid_email(email):
        err["email"] = "Enter a valid email address."
    elif not auth.is_gmail(email):
        err["email"] = "Doctors register with their Gmail address (…@gmail.com)."
    elif _email_taken(email):
        err["email"] = "An account with this email already exists."
    mob = _mobile(data.get("mobile"))
    if not mob:
        err["mobile"] = "Enter a valid 10-digit Indian mobile number."
    pw, pw2 = data.get("password") or "", data.get("confirm_password") or ""
    probs = auth.password_problems(pw, {"username": email, "email": email})
    if probs:
        err["password"] = "Password needs " + ", ".join(probs) + "."
    elif pw != pw2:
        err["confirm_password"] = "Passwords do not match."
    regno = (data.get("registration_number") or "").strip()
    if regno and not (3 <= len(regno) <= 30):
        err["registration_number"] = "Registration number looks invalid."
    doc_fields = {"doctor_name": data.get("full_name"), "gender": data.get("gender") or "", "specialization": data.get("specialization"),
                  "department": data.get("department"), "qualification": data.get("qualification"), "experience_years": data.get("experience_years"),
                  "consultation_fee": data.get("consultation_fee"), "availability_days": data.get("availability_days"),
                  "consultation_start_time": data.get("consultation_start_time"), "consultation_end_time": data.get("consultation_end_time"),
                  "emergency_availability": data.get("emergency_availability") or "No"}
    clean, derr = da.normalise({k: v for k, v in doc_fields.items() if v not in (None, "")})
    for f in da.REQUIRED_FOR_ADD:
        if not clean.get(f) and f not in derr:
            derr[f] = f"{da.LABELS[f]} is required."
    rec = {"operation_fee_range": "Not applicable", "evening_consultation": "", "operation_days": "", "operation_start_time": "", "operation_end_time": "",
           "doctor_status": "Active", "gender": clean.get("gender") or "Not specified"} | clean
    derr |= da.check_record(rec)
    keymap = {"doctor_name": "full_name"}
    err |= {keymap.get(k, k): v for k, v in derr.items()}
    if rec.get("doctor_name") and rec.get("department"):
        dup = q("SELECT doctor_id FROM doctors WHERE lower(doctor_name)=lower(?) AND department=?", (rec["doctor_name"], rec["department"]))
        if dup:
            err["full_name"] = f"{rec['doctor_name']} already exists in {rec['department']} ({dup[0]['doctor_id']}). Ask the administrator to create your login instead."
    account = {"email": email, "mobile": mob or "", "full_name": rec.get("doctor_name") or "", "registration_number": regno}
    return rec, account, err


def propose_doctor_registration(data: dict) -> dict:
    rec, account, err = validate_doctor_registration(data)
    if err:
        return {"ok": False, "errors": err}
    claim = secrets.token_urlsafe(16)
    payload = {"doctor": rec, "account": account, "password_hash": auth.hash_password(data["password"]),
               "claim_hash": hashlib.sha256(claim.encode()).hexdigest()}
    fields = [{"label": REG_LABELS["full_name"], "value": rec["doctor_name"]}, {"label": REG_LABELS["email"], "value": account["email"]},
              {"label": REG_LABELS["mobile"], "value": account["mobile"]}] + [
        {"label": da.LABELS[k], "value": rec[k]} for k in ("specialization", "department", "qualification", "experience_years", "consultation_fee",
                                                           "availability_days", "consultation_start_time", "consultation_end_time", "emergency_availability") if rec.get(k)]
    if account["registration_number"]:
        fields.append({"label": REG_LABELS["registration_number"], "value": account["registration_number"]})
    preview = {"title": "Confirm doctor registration", "summary": f"Register {rec['doctor_name']} ({rec['department']})", "fields": fields,
               "warnings": ["Your email address will show as 'pending verification': this installation has no e-mail service.",
                            "A Super Admin must approve the account before you can see patients or appointments."]}
    res = actions.propose("user", "register_doctor", None, payload, preview, target_id=account["email"], origin="public")
    if res.get("ok"):
        res["claim"] = claim
    return res


def confirm_doctor_registration(action_id: str, claim: str) -> dict:
    a = actions.get(action_id)
    if not a or a["domain"] != "user" or a["kind"] != "register_doctor":
        return {"ok": False, "error": "Unknown registration request."}
    if not secrets.compare_digest(a["payload"].get("claim_hash", ""), hashlib.sha256((claim or "").encode()).hexdigest()):
        return {"ok": False, "error": "Invalid confirmation code."}
    if a["status"] != "pending":
        return {"ok": a["status"] == "executed", "error": f"This registration is {a['status']}."}
    if time.time() > a["expires_at"]:
        store.execute("UPDATE pending_actions SET status='expired' WHERE action_id=?", (action_id,))
        return {"ok": False, "error": "This registration expired. Please submit it again."}
    p = a["payload"]
    with actions.CONFIRM_LOCK, store.tx() as c:
        if c.execute("SELECT 1 FROM users WHERE email=? OR username=?", (p["account"]["email"], p["account"]["email"])).fetchone():
            raise_msg = "An account with this email already exists."
            c.execute("UPDATE pending_actions SET status='failed' WHERE action_id=?", (action_id,))
            return {"ok": False, "error": raise_msg}
        uid = store.next_id(c, "users", "user_id", "USR", 4)
        c.execute("""INSERT INTO users (user_id, username, email, full_name, mobile, role, status, email_verified, password_hash, must_change_password,
                     registration, created_at, created_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (uid, p["account"]["email"], p["account"]["email"], p["account"]["full_name"], p["account"]["mobile"], "doctor", "pending_approval", 0,
                   p["password_hash"], 0, json.dumps({"doctor": p["doctor"], "registration_number": p["account"]["registration_number"]}, ensure_ascii=False),
                   store.now_str(), "self-registration"))
        c.execute("UPDATE pending_actions SET status='executed', executed_at=?, result=? WHERE action_id=?",
                  (time.time(), json.dumps({"user_id": uid}), action_id))
        store.notify(store.users_with_role("admin", c), "approval", f"Doctor registration awaiting approval: {p['account']['full_name']}",
                     f"{p['doctor']['specialization']}, {p['doctor']['department']} · {p['account']['email']}", "#/users", c=c)
        store.audit("user.register_doctor", "success", {"email": p["account"]["email"]}, user={"user_id": uid, "username": p["account"]["email"], "role": "doctor"},
                    action_id=action_id, domain="user", target_id=uid, origin="public", c=c)
    return {"ok": True, "user_id": uid, "status": "pending_approval",
            "message": "Registration saved. You can sign in, but patient and appointment data stay locked until a Super Admin approves your account."}


actions.register("user", "register_doctor", ("users.manage",), lambda a, u: (_ for _ in ()).throw(ValueError("Applicants confirm their own registration.")),
                 "Doctor self-registration")


# ---------------------------------------------------------------- Super Admin operations (proposals)
def _user_rows(u: dict) -> list[dict]:
    return [{"label": k, "value": v} for k, v in (("User ID", u["user_id"]), ("Username", u["username"]), ("Name", u["full_name"]),
                                                    ("Role", auth.ROLES.get(u["role"])), ("Status", u["status"]), ("Email", u.get("email") or ""),
                                                    ("Doctor ID", u.get("doctor_id") or "")) if v]


def propose_approval(admin: dict, user_id: str, decision: str, note: str = "") -> dict:
    u = auth.get_user(user_id)
    if not u or u["role"] != "doctor" or u["status"] != "pending_approval":
        return {"ok": False, "errors": {"_": "No pending doctor registration with this user ID."}}
    reg = json.loads(u["registration"] or "{}")
    if decision == "reject":
        preview = {"title": "Confirm rejection", "summary": f"Reject the registration of {u['full_name']} ({u['email']})", "fields": _user_rows(u),
                   "warnings": ["The applicant will not be able to sign in."]}
        return actions.propose("user", "reject_doctor", admin, {"user_id": user_id, "note": note[:200]}, preview, before={"status": u["status"]}, target_id=user_id)
    doc = reg.get("doctor") or {}
    clean, err = da.normalise({k: v for k, v in doc.items() if k in da.EDITABLE and v not in ("", "Not specified")})
    err |= da.check_record({**doc, **clean})
    dup = q("SELECT doctor_id FROM doctors WHERE lower(doctor_name)=lower(?) AND department=?", (doc.get("doctor_name", ""), doc.get("department", "")))
    if dup:
        err["doctor_name"] = f"A doctor with this name already exists in {doc.get('department')} ({dup[0]['doctor_id']})."
    if err:
        return {"ok": False, "errors": err}
    nxt = (q("SELECT MAX(CAST(substr(doctor_id, 4) AS INTEGER)) n FROM doctors")[0]["n"] or 0) + 1
    preview = {"title": "Confirm doctor approval", "summary": f"Approve {u['full_name']} and add them to the doctor directory",
               "fields": [{"label": da.LABELS.get(k, k), "value": v} for k, v in doc.items() if v and k in da.LABELS] +
                         [{"label": "Login email", "value": u["email"]}, {"label": "Registration no.", "value": reg.get("registration_number") or "Not provided"}],
               "warnings": ["Email ownership has not been verified (no e-mail service). Verify the doctor's identity and medical registration offline."],
               "note": f"Doctor ID assigned on confirmation (next available: DOC{nxt:04d}). The account becomes active immediately."}
    return actions.propose("user", "approve_doctor", admin, {"user_id": user_id, "doctor": {**doc, **clean}, "verified_email": bool(reg.get("email_checked"))},
                           preview, before={"status": u["status"]}, target_id=user_id)


def _exec_approve(a: dict, admin: dict) -> dict:
    p = a["payload"]
    u = auth.get_user(p["user_id"])
    if not u or u["status"] != "pending_approval":
        raise ValueError("This registration is no longer pending.")
    rec = {**p["doctor"], "joining_date": time.strftime("%Y-%m-%d"), "exit_date": "", "performs_surgery": "Yes" if p["doctor"].get("operation_days") else "No"}

    def link(result: dict) -> None:
        with store.tx() as c:
            n = c.execute("UPDATE users SET status='active', doctor_id=?, approved_by=?, approved_at=? WHERE user_id=? AND status='pending_approval'",
                          (result["doctor_id"], admin["username"], store.now_str(), p["user_id"])).rowcount
            if n != 1:
                raise ValueError("The account changed while approving.")
            store.notify([p["user_id"]], "approval", "Your account was approved", f"Doctor ID {result['doctor_id']}. You can now see your appointments.", "#/home", c=c)
    res = da.execute({"kind": "add", "payload": rec, "before": None, "preview": {}, "target_id": "", "doctor_id": ""}, admin, extra_user_update=link)
    return {"operation": "approved", "user_id": p["user_id"], "doctor_id": res["doctor_id"], "target_id": p["user_id"], "doctor_name": res["doctor_name"]}


def _exec_reject(a: dict, admin: dict) -> dict:
    n = store.execute("UPDATE users SET status='rejected', approved_by=?, approved_at=? WHERE user_id=? AND status='pending_approval'",
                      (admin["username"], store.now_str(), a["payload"]["user_id"]))
    if not n:
        raise ValueError("This registration is no longer pending.")
    auth.end_sessions(a["payload"]["user_id"])
    return {"operation": "rejected", "user_id": a["payload"]["user_id"], "target_id": a["payload"]["user_id"]}


def propose_create_user(admin: dict, data: dict) -> dict:
    """Receptionist (or additional Super Admin) account, or a login for an existing doctor record."""
    role = data.get("role") or "receptionist"
    if role not in auth.ROLES:
        return {"ok": False, "errors": {"role": "Unknown role."}}
    err = {}
    full = " ".join((data.get("full_name") or "").split())
    email = (data.get("email") or "").strip().lower()
    username = (data.get("username") or "").strip().lower()
    mob = _mobile(data.get("mobile")) if data.get("mobile") else ""
    doctor_id = ""
    if role == "doctor":
        d = da.get_doctor((data.get("doctor_id") or "").upper())
        if not d:
            err["doctor_id"] = "Choose an existing doctor record."
        elif store.row("SELECT 1 FROM users WHERE doctor_id=?", (d["doctor_id"],)):
            err["doctor_id"] = f"{d['doctor_name']} already has a login."
        else:
            doctor_id, full = d["doctor_id"], d["doctor_name"]
        if not auth.is_gmail(email):
            err["email"] = "Doctor logins use the doctor's Gmail address."
        username = email
    else:
        if not (2 <= len(full) <= 60):
            err["full_name"] = "Full name is required."
        if not username or not username.replace(".", "").replace("_", "").isalnum() or not (3 <= len(username) <= 30):
            err["username"] = "Username: 3-30 letters, digits, dots or underscores."
        if email and not auth.valid_email(email):
            err["email"] = "Email is not valid."
    if data.get("mobile") and not mob:
        err["mobile"] = "Mobile number is not valid."
    if username and store.row("SELECT 1 FROM users WHERE username=? OR email=?", (username, username)):
        err["username" if role != "doctor" else "email"] = "This username / email is already in use."
    if email and _email_taken(email):
        err["email"] = "This email is already in use."
    if err:
        return {"ok": False, "errors": err}
    rows = [{"label": "Role", "value": auth.ROLES[role]}, {"label": "Name", "value": full}, {"label": "Username", "value": username},
            {"label": "Email", "value": email or "—"}, {"label": "Mobile", "value": mob or "—"}] + ([{"label": "Doctor ID", "value": doctor_id}] if doctor_id else [])
    pw_note = ("Initial password: the default doctor password from server configuration (change required at first login)." if role == "doctor"
               else "A one-time temporary password is generated and shown once after confirmation (change required at first login).")
    preview = {"title": f"Confirm new {auth.ROLES[role]} account", "summary": f"Create {auth.ROLES[role]} account for {full}", "fields": rows, "note": pw_note}
    return actions.propose("user", "create", admin, {"role": role, "full_name": full, "username": username, "email": email, "mobile": mob, "doctor_id": doctor_id},
                           preview, target_id=username)


def _exec_create(a: dict, admin: dict) -> dict:
    p = a["payload"]
    temp = config.DEFAULT_DOCTOR_PASSWORD if p["role"] == "doctor" else _temp_password()
    with store.tx() as c:
        if c.execute("SELECT 1 FROM users WHERE username=? OR (email != '' AND email=?)", (p["username"], p["email"] or "-")).fetchone():
            raise ValueError("This username / email was taken after the request was prepared.")
        uid = store.next_id(c, "users", "user_id", "USR", 4)
        c.execute("""INSERT INTO users (user_id, username, email, full_name, mobile, role, doctor_id, status, email_verified, password_hash, must_change_password,
                     created_at, created_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (uid, p["username"], p["email"], p["full_name"], p["mobile"], p["role"], p["doctor_id"] or None, "active", 0, auth.hash_password(temp), 1,
                   store.now_str(), admin["username"]))
    out = {"operation": "created", "user_id": uid, "target_id": uid, "username": p["username"], "role": p["role"]}
    if p["role"] != "doctor":
        out["temporary_password"] = temp           # shown once to the confirming admin; never stored in plaintext
    return out


EDITABLE_USER = ["full_name", "email", "mobile", "status", "role", "extra_permissions", "email_verified"]


def propose_update_user(admin: dict, user_id: str, changes: dict) -> dict:
    u = auth.get_user(user_id)
    if not u:
        return {"ok": False, "errors": {"_": "User not found."}}
    err, new = {}, {}
    for k, v in (changes or {}).items():
        if k not in EDITABLE_USER:
            continue
        if k == "full_name":
            v = " ".join(str(v).split())
            if not (2 <= len(v) <= 60):
                err[k] = "Name is required."
            new[k] = v
        elif k == "email":
            v = str(v).strip().lower()
            if v and not auth.valid_email(v):
                err[k] = "Invalid email."
            elif v and _email_taken(v, user_id):
                err[k] = "Email already in use."
            elif u["role"] == "doctor" and v and not auth.is_gmail(v):
                err[k] = "Doctor logins use a Gmail address."
            new[k] = v
        elif k == "mobile":
            m = _mobile(v) if v else ""
            if v and not m:
                err[k] = "Invalid mobile number."
            new[k] = m
        elif k == "status":
            if v not in ("active", "inactive"):
                err[k] = "Status must be active or inactive."
            elif u["status"] in ("pending_approval", "rejected"):
                err[k] = "Use approve / reject for registrations."
            new[k] = v
        elif k == "role":
            if v not in ("admin", "receptionist") or u["role"] == "doctor":
                err[k] = "Role can be switched only between Receptionist and Super Admin (doctor accounts are tied to doctor records)."
            new[k] = v
        elif k == "extra_permissions":
            vals = sorted(set(v or []))
            bad = [p for p in vals if p not in auth.GRANTABLE]
            if bad:
                err[k] = f"Not grantable: {', '.join(bad)}."
            new[k] = json.dumps(vals)
        elif k == "email_verified":
            new[k] = 1 if v else 0
    if user_id == admin["user_id"] and (new.get("status") == "inactive" or new.get("role", "admin") != "admin"):
        err["status"] = "You cannot deactivate or demote your own account."
    if u["role"] == "admin" and (new.get("status") == "inactive" or new.get("role", "admin") != "admin"):
        if (store.scalar("SELECT COUNT(*) FROM users WHERE role='admin' AND status='active'") or 0) <= 1:
            err["role"] = "At least one active Super Admin must remain."
    if err:
        return {"ok": False, "errors": err}
    diff = [{"field": k, "label": k.replace("_", " ").title(), "old": str(u.get(k) if u.get(k) is not None else ""), "new": str(v)} for k, v in new.items()
            if str(u.get(k) if u.get(k) is not None else "") != str(v)]
    if not diff:
        return {"ok": False, "errors": {"_": "No changes."}}
    warn = ["The user is signed out of all sessions."] if new.get("status") == "inactive" else []
    preview = {"title": "Confirm account update", "summary": f"Update {u['full_name'] or u['username']} ({u['user_id']})", "changes": diff, "warnings": warn}
    return actions.propose("user", "update", admin, {"user_id": user_id, "changes": {d["field"]: new[d["field"]] for d in diff}}, preview,
                           before={k: u.get(k) for k in new}, target_id=user_id)


def _exec_update(a: dict, admin: dict) -> dict:
    p = a["payload"]
    u = auth.get_user(p["user_id"])
    if not u or any(u.get(k) != v for k, v in a["before"].items()):
        raise ValueError("The account changed after this request was prepared.")
    with store.tx() as c:
        c.execute(f"UPDATE users SET {', '.join(k + '=?' for k in p['changes'])} WHERE user_id=?", list(p["changes"].values()) + [p["user_id"]])
    if p["changes"].get("status") == "inactive" or "role" in p["changes"]:
        auth.end_sessions(p["user_id"])
    return {"operation": "updated", "user_id": p["user_id"], "target_id": p["user_id"], "changes": list(p["changes"])}


def propose_reset(admin: dict, user_id: str) -> dict:
    u = auth.get_user(user_id)
    if not u or u["status"] in ("rejected",):
        return {"ok": False, "errors": {"_": "User not found."}}
    preview = {"title": "Confirm password reset", "summary": f"Issue a temporary password for {u['full_name'] or u['username']}", "fields": _user_rows(u),
               "warnings": ["Verify the person's identity first (in person or by phone).", "All their sessions are signed out; they must change the password at next login."]}
    return actions.propose("user", "reset_password", admin, {"user_id": user_id}, preview, target_id=user_id)


def _exec_reset(a: dict, admin: dict) -> dict:
    uid = a["payload"]["user_id"]
    temp = _temp_password()
    with store.tx() as c:
        if not c.execute("UPDATE users SET password_hash=?, must_change_password=1, failed_attempts=0, locked_until=0 WHERE user_id=?",
                         (auth.hash_password(temp), uid)).rowcount:
            raise ValueError("User not found.")
        c.execute("UPDATE password_resets SET status='done', handled_by=?, handled_at=? WHERE user_id=? AND status='open'", (admin["username"], store.now_str(), uid))
    auth.end_sessions(uid)
    return {"operation": "password reset", "user_id": uid, "target_id": uid, "temporary_password": temp}


SETTINGS_RULES = {"slot_minutes": (5, 60), "booking_window_days": (1, 90), "max_reschedules": (0, 10), "receptionist_can_cancel": (0, 1),
                  "pending_action_ttl_seconds": (60, 3600)}
SETTINGS_LABELS = {"slot_minutes": "Default appointment slot (minutes)", "booking_window_days": "Booking window (days ahead)",
                   "max_reschedules": "Free reschedules per appointment", "receptionist_can_cancel": "Receptionists may cancel appointments (1/0)",
                   "pending_action_ttl_seconds": "Confirmation expiry (seconds)"}


def settings() -> dict:
    return {k: {"value": store.setting(k), "label": SETTINGS_LABELS[k], "min": lo, "max": hi} for k, (lo, hi) in SETTINGS_RULES.items()}


def propose_settings(admin: dict, changes: dict) -> dict:
    err, diff = {}, []
    for k, v in (changes or {}).items():
        if k not in SETTINGS_RULES:
            continue
        try:
            n = int(v)
            lo, hi = SETTINGS_RULES[k]
            assert lo <= n <= hi
        except (ValueError, TypeError, AssertionError):
            err[k] = f"Must be a whole number between {SETTINGS_RULES[k][0]} and {SETTINGS_RULES[k][1]}."
            continue
        if str(n) != store.setting(k):
            diff.append({"field": k, "label": SETTINGS_LABELS[k], "old": store.setting(k), "new": str(n)})
    if err:
        return {"ok": False, "errors": err}
    if not diff:
        return {"ok": False, "errors": {"_": "No changes."}}
    preview = {"title": "Confirm settings change", "summary": "Update hospital settings", "changes": diff}
    return actions.propose("settings", "update", admin, {"changes": {d["field"]: d["new"] for d in diff}}, preview,
                           before={d["field"]: d["old"] for d in diff}, target_id="settings")


def _exec_settings(a: dict, admin: dict) -> dict:
    with store.tx() as c:
        for k, v in a["payload"]["changes"].items():
            cur = c.execute("SELECT value FROM settings WHERE key=?", (k,)).fetchone()
            if cur and cur[0] != a["before"][k]:
                raise ValueError("Settings changed after this request was prepared.")
            c.execute("INSERT INTO settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))
    return {"operation": "settings updated", "target_id": "settings", "changes": a["payload"]["changes"]}


actions.register("user", "approve_doctor", ("doctors.approve",), _exec_approve, "Doctor approval")
actions.register("user", "reject_doctor", ("doctors.approve",), _exec_reject, "Doctor rejection")
actions.register("user", "create", ("users.manage",), _exec_create, "Account creation")
actions.register("user", "update", ("users.manage",), _exec_update, "Account update")
actions.register("user", "reset_password", ("users.manage",), _exec_reset, "Password reset")
actions.register("settings", "update", ("settings.manage",), _exec_settings, "Settings update")


def list_users(role: str = "", status: str = "") -> list[dict]:
    w, a = [], []
    if role:
        w.append("role=?")
        a.append(role)
    if status:
        w.append("status=?")
        a.append(status)
    rows = store.rows(f"SELECT * FROM users {'WHERE ' + ' AND '.join(w) if w else ''} ORDER BY role, status, full_name", a)
    stats = {r["created_by"]: r["n"] for r in store.rows("SELECT created_by, COUNT(*) n FROM appointments GROUP BY created_by")}
    out = []
    for r in rows:
        pu = auth.public(r)
        pu["appointments_booked"] = stats.get(r["username"], 0)
        out.append(pu)
    return out


def reset_requests() -> list[dict]:
    return store.rows("""SELECT r.*, u.username, u.full_name, u.role FROM password_resets r JOIN users u USING(user_id) WHERE r.status='open'
                         ORDER BY r.requested_at DESC""")
