"""REST API for the multi-role portal: authentication, users, appointments, availability, allocation, registration, consultations.

Every route resolves the user from the server-side session (auth.require); write routes only *propose* changes, which are
executed by POST /api/actions/{id}/confirm (server/api.py) after an explicit click.
"""
from __future__ import annotations

from collections import Counter
from datetime import date, timedelta

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from . import access, actions, auth, clinical, registration, scheduling, store, users_admin
from .api import _guard_mutation, _ready
from .auth import require
from .hospital import norm_pid, q, q1

router = APIRouter(prefix="/api")


def _client(request: Request) -> tuple[str, str]:
    return (request.client.host if request.client else ""), request.headers.get("user-agent", "")


def _out(res: dict) -> dict:
    if res.get("forbidden"):
        raise HTTPException(403, res.get("error") or next(iter((res.get("errors") or {}).values()), "Not permitted."))
    return res


# ---------------------------------------------------------------- auth
@router.post("/auth/login")
def login(request: Request, body: dict = Body(...)):
    _guard_mutation(request)
    ip, ua = _client(request)
    u, token, err = auth.login(str(body.get("username", ""))[:120], str(body.get("password", ""))[:200], ip, ua)
    if not u:
        return JSONResponse({"ok": False, "error": err}, status_code=401)
    resp = JSONResponse({"ok": True, "user": auth.public(u)})
    auth.set_cookie(resp, token, secure=request.url.scheme == "https")
    return resp


@router.post("/auth/logout")
def logout(request: Request):
    _guard_mutation(request)
    u = auth.user_from_token(auth.token_of(request))
    auth.logout(auth.token_of(request))
    if u:
        store.audit("logout", "success", {}, user=u, domain="auth", target_id=u["user_id"])
    resp = JSONResponse({"ok": True})
    auth.clear_cookie(resp)
    return resp


@router.get("/auth/me")
def me(request: Request):
    u = auth.user_from_token(auth.token_of(request))
    if not u:
        raise HTTPException(401, "Please sign in.")
    out = auth.public(u)
    if u.get("doctor_id"):
        d = scheduling.doctor(u["doctor_id"])
        out["doctor"] = scheduling._dsum(d) if d else None
    out["default_password_in_use"] = bool(u["demo_account"]) and auth.verify_password(
        auth.config.INITIAL_ADMIN_PASSWORD if u["role"] == "admin" else auth.config.DEFAULT_DOCTOR_PASSWORD, u["password_hash"])
    return out


@router.post("/auth/change-password")
def change_password(request: Request, body: dict = Body(...)):
    _guard_mutation(request)
    u = auth.user_from_token(auth.token_of(request))
    if not u:
        raise HTTPException(401, "Please sign in.")
    return auth.change_password(u, str(body.get("current_password", "")), str(body.get("new_password", "")), auth.token_of(request))


@router.post("/auth/forgot")
def forgot(request: Request, body: dict = Body(...)):
    _guard_mutation(request)
    return auth.request_reset(str(body.get("username", ""))[:120])


@router.get("/auth/register-options")
def register_options():
    _ready()
    from . import doctor_admin as da
    o = da.form_options()
    return {k: o[k] for k in ("departments", "specializations", "days", "emergency", "genders")}


@router.post("/auth/register-doctor")
def register_doctor(request: Request, body: dict = Body(...)):
    _guard_mutation(request)
    _ready()
    return users_admin.propose_doctor_registration(body)


@router.post("/auth/register-doctor/confirm")
def register_doctor_confirm(request: Request, body: dict = Body(...)):
    _guard_mutation(request)
    return users_admin.confirm_doctor_registration(str(body.get("action_id", "")), str(body.get("claim", "")))


# ---------------------------------------------------------------- users & settings (Super Admin)
@router.get("/users")
def users(role: str = "", status: str = "", user: dict = Depends(require("users.manage"))):
    return {"items": users_admin.list_users(role, status), "resets": users_admin.reset_requests(),
            "permissions": auth.PERMISSIONS, "grantable": auth.GRANTABLE, "role_permissions": {k: sorted(v) for k, v in auth.ROLE_PERMISSIONS.items()},
            "doctors_without_login": _doctors_without_login()}


def _doctors_without_login() -> list[dict]:
    have = {r["doctor_id"] for r in store.rows("SELECT doctor_id FROM users WHERE doctor_id IS NOT NULL AND doctor_id != ''")}
    return [d for d in q("SELECT doctor_id, doctor_name, department FROM doctors WHERE doctor_status='Active' ORDER BY doctor_name") if d["doctor_id"] not in have]


@router.post("/users")
def create_user(request: Request, body: dict = Body(...), user: dict = Depends(require("users.manage"))):
    _guard_mutation(request)
    return _out(users_admin.propose_create_user(user, body))


@router.put("/users/{user_id}")
def update_user(user_id: str, request: Request, body: dict = Body(...), user: dict = Depends(require("users.manage"))):
    _guard_mutation(request)
    return _out(users_admin.propose_update_user(user, user_id, body))


@router.post("/users/{user_id}/approval")
def approve_user(user_id: str, request: Request, body: dict = Body(...), user: dict = Depends(require("doctors.approve"))):
    _guard_mutation(request)
    return _out(users_admin.propose_approval(user, user_id, "reject" if body.get("decision") == "reject" else "approve", str(body.get("note", ""))))


@router.post("/users/{user_id}/reset-password")
def reset_password(user_id: str, request: Request, user: dict = Depends(require("users.manage"))):
    _guard_mutation(request)
    return _out(users_admin.propose_reset(user, user_id))


@router.get("/settings")
def get_settings(user: dict = Depends(require())):
    return {"settings": users_admin.settings(), "editable": auth.has(user, "settings.manage")}


@router.put("/settings")
def put_settings(request: Request, body: dict = Body(...), user: dict = Depends(require("settings.manage"))):
    _guard_mutation(request)
    return _out(users_admin.propose_settings(user, body))


# ---------------------------------------------------------------- appointments
APPT_VIEW = require("appointments.view_all", "appointments.view_own", any_of=True)


@router.get("/appointments")
def list_appointments(request: Request, page: int = 1, page_size: int = 50, user: dict = Depends(APPT_VIEW)):
    p = dict(request.query_params)
    return scheduling.list_appointments(user, date_from=p.get("date_from", ""), date_to=p.get("date_to", ""), status=p.get("status", ""),
                                        doctor_id=p.get("doctor_id", ""), patient_id=p.get("patient_id", ""), department=p.get("department", ""),
                                        flag=p.get("flag", ""), search=p.get("search", ""), page=page, page_size=page_size)


@router.get("/appointments/stats")
def appointment_stats(user: dict = Depends(APPT_VIEW)):
    return scheduling.appointment_stats(user)


@router.get("/appointments/overview")
def appointments_overview(user: dict = Depends(require("appointments.view_all"))):
    """Super Admin / reception view: department-wise, doctor-wise, trends, conflicts."""
    rows = store.rows("SELECT appointment_id, department, doctor_name, doctor_id, appt_date, appt_time, status, review_flag, booking_source FROM appointments")
    active = [r for r in rows if r["status"] not in ("Cancelled", "Rescheduled")]
    by_day = Counter(r["appt_date"] for r in active)
    days = sorted(by_day)
    slots = Counter((r["doctor_id"], r["appt_date"], r["appt_time"]) for r in rows if r["status"] in scheduling.ACTIVE)
    conflicts = [r for r in rows if r["review_flag"] and r["status"] in scheduling.OPEN]
    return {"by_department": Counter(r["department"] for r in active).most_common(), "by_doctor": Counter(r["doctor_name"] for r in active).most_common(12),
            "by_status": Counter(r["status"] for r in rows).most_common(), "by_source": Counter(r["booking_source"] for r in rows).most_common(),
            "trend": {"labels": days[-60:], "data": [by_day[d] for d in days[-60:]]},
            "conflicts": conflicts, "double_booked_slots": [{"doctor_id": k[0], "date": k[1], "time": k[2]} for k, n in slots.items() if n > 1],
            "total": len(rows)}


@router.get("/appointments/{appointment_id}")
def appointment_detail(appointment_id: str, user: dict = Depends(APPT_VIEW)):
    ap = scheduling.get_appointment(appointment_id)
    if not ap or (user["role"] == "doctor" and ap["doctor_id"] != user.get("doctor_id")):
        if ap:
            store.audit("appointment.view", "denied", {"appointment_id": appointment_id}, user=user, domain="security", target_id=ap["patient_id"])
        raise HTTPException(404 if not ap else 403, "Appointment not found." if not ap else "This appointment belongs to another doctor.")
    out = {"appointment": ap, "history": store.rows("SELECT appointment_id, appt_date, appt_time, status, doctor_name FROM appointments WHERE patient_id=? "
                                                    "ORDER BY appt_date DESC LIMIT 15", (ap["patient_id"],))}
    if access.can_view_clinical(user, ap["patient_id"]):
        out["clinical"] = clinical.appointment_context(ap)
        out["consultations"] = [c for c in clinical.consultations_for(ap["patient_id"]) if c["appointment_id"] == appointment_id]
        store.audit("patient.view_clinical", "viewed", {"via": appointment_id}, user=user, domain="patient", target_id=ap["patient_id"])
    out["patient"] = scheduling.patient_brief(ap["patient_id"])
    return out


@router.post("/appointments")
def book(request: Request, body: dict = Body(...), user: dict = Depends(require("appointments.book"))):
    _guard_mutation(request)
    _ready()
    return _out(scheduling.propose_book(user, patient_id=str(body.get("patient_id", "")), doctor_id=str(body.get("doctor_id", "")),
                                        appt_date=str(body.get("appt_date", "")), appt_time=str(body.get("appt_time", "")), reason=str(body.get("reason", "")),
                                        appointment_type=str(body.get("appointment_type") or "New consultation"),
                                        previous_diagnosis_code=str(body.get("previous_diagnosis_code") or ""), previous_diagnosis=str(body.get("previous_diagnosis") or ""),
                                        booking_source="admin" if user["role"] == "admin" else "reception-desk",
                                        allocation_reason=str(body.get("allocation_reason") or "")))


@router.post("/appointments/{appointment_id}/reschedule")
def reschedule(appointment_id: str, request: Request, body: dict = Body(...), user: dict = Depends(require("appointments.book", "appointments.manage_all", any_of=True))):
    _guard_mutation(request)
    return _out(scheduling.propose_reschedule(user, appointment_id, appt_date=str(body.get("appt_date", "")), appt_time=str(body.get("appt_time", "")),
                                              doctor_id=body.get("doctor_id") or None, reason=str(body.get("reason", ""))))


@router.post("/appointments/{appointment_id}/status")
def set_status(appointment_id: str, request: Request, body: dict = Body(...),
               user: dict = Depends(require("appointments.arrival", "appointments.update_own", "appointments.manage_all", "appointments.cancel", any_of=True))):
    _guard_mutation(request)
    return _out(scheduling.propose_status(user, appointment_id, str(body.get("status", "")), str(body.get("note", ""))))


@router.post("/appointments/{appointment_id}/consultation")
def consultation(appointment_id: str, request: Request, body: dict = Body(...), user: dict = Depends(require("clinical.write"))):
    _guard_mutation(request)
    return _out(clinical.propose_consultation(user, appointment_id, body))


@router.post("/appointments/escalate")
def escalate(request: Request, body: dict = Body(...), user: dict = Depends(require("appointments.book"))):
    _guard_mutation(request)
    store.notify(store.users_with_role("admin"), "review", "Manual scheduling needed",
                 f"{user['full_name'] or user['username']}: {str(body.get('summary', ''))[:200]}", "#/appointments")
    store.audit("appointment.escalate", "sent", {"summary": str(body.get("summary", ""))[:200]}, user=user, domain="appointment")
    return {"ok": True}


# ---------------------------------------------------------------- availability & allocation
@router.get("/availability/board")
def availability_board(day: str = "", department: str = "", user: dict = Depends(require("availability.view"))):
    d = scheduling.parse_date(day) or date.today()
    return {"date": d.isoformat(), "doctors": scheduling.availability_board(d, department)}


@router.get("/availability/{doctor_id}")
def doctor_availability(doctor_id: str, user: dict = Depends(require("availability.view"))):
    if not scheduling.doctor(doctor_id):
        raise HTTPException(404, "Doctor not found")
    av = scheduling.availability(doctor_id)
    today = date.today()
    return {"availability": av, "leaves": scheduling.leaves(doctor_id, today.isoformat()),
            "next_available": scheduling.next_available(doctor_id, today, 21, 5),
            "week": [{"date": (today + timedelta(days=i)).isoformat(), **{k: v for k, v in scheduling.day_slots(doctor_id, today + timedelta(days=i), av).items()
                                                                         if k in ("working", "reason", "free", "booked")}} for i in range(14)],
            "editable": user["role"] == "admin" or user.get("doctor_id") == doctor_id}


@router.get("/availability/{doctor_id}/slots")
def doctor_slots(doctor_id: str, day: str = "", user: dict = Depends(require("availability.view"))):
    d = scheduling.parse_date(day) or date.today()
    if not scheduling.doctor(doctor_id):
        raise HTTPException(404, "Doctor not found")
    return {"doctor_id": doctor_id, **scheduling.day_slots(doctor_id, d)}


@router.put("/availability/{doctor_id}")
def update_availability(doctor_id: str, request: Request, body: dict = Body(...),
                        user: dict = Depends(require("availability.manage_own", "availability.manage_all", any_of=True))):
    _guard_mutation(request)
    return _out(scheduling.propose_availability(user, doctor_id, body))


@router.post("/availability/{doctor_id}/leave")
def add_leave(doctor_id: str, request: Request, body: dict = Body(...),
              user: dict = Depends(require("availability.manage_own", "availability.manage_all", any_of=True))):
    _guard_mutation(request)
    return _out(scheduling.propose_leave(user, doctor_id, str(body.get("date_from", "")), str(body.get("date_to", "")), str(body.get("reason", ""))))


@router.delete("/availability/leave/{leave_id}")
def cancel_leave(leave_id: str, request: Request, user: dict = Depends(require("availability.manage_own", "availability.manage_all", any_of=True))):
    _guard_mutation(request)
    return _out(scheduling.propose_cancel_leave(user, leave_id))


@router.post("/allocation/recommend")
def recommend(request: Request, body: dict = Body(...), user: dict = Depends(require("appointments.book"))):
    _guard_mutation(request)
    _ready()
    pid = body.get("patient_id")
    if pid and user["role"] == "doctor" and not access.doctor_can_see(user.get("doctor_id") or "", norm_pid(pid) or ""):
        raise HTTPException(403, "Not your patient.")
    age = None
    if body.get("date_of_birth"):
        dob = scheduling.parse_date(body["date_of_birth"])
        age = registration.age_on(dob) if dob else None
    return scheduling.recommend(patient_id=pid, reason=str(body.get("reason", "")), department=body.get("department") or None,
                                follow_up_code=body.get("follow_up_code") or None, preferred_date=body.get("preferred_date") or None,
                                preferred_time=body.get("preferred_time") or None, preferred_doctor=body.get("preferred_doctor") or None, age=age)


# ---------------------------------------------------------------- registration & identification
@router.get("/registration/options")
def registration_options(user: dict = Depends(require("patients.create", "appointments.book", any_of=True))):
    _ready()
    return registration.options()


@router.post("/registration/validate")
def registration_validate(request: Request, body: dict = Body(...), user: dict = Depends(require("patients.create"))):
    _guard_mutation(request)
    v = registration.validate_registration(body.get("fields") or body)
    return {k: v[k] for k in ("clean", "errors", "missing", "duplicates", "complete")}


@router.post("/registration/identify")
def identify(request: Request, body: dict = Body(...), user: dict = Depends(require("patients.view_basic", "patients.view_all", any_of=True))):
    _guard_mutation(request)
    return registration.identify(patient_id=str(body.get("patient_id") or ""), mobile=str(body.get("mobile") or ""), name=str(body.get("name") or ""),
                                 date_of_birth=str(body.get("date_of_birth") or ""), user=user)


@router.post("/registration/verify")
def verify(request: Request, body: dict = Body(...), user: dict = Depends(require("patients.view_basic", "patients.view_all", any_of=True))):
    _guard_mutation(request)
    return registration.verify(str(body.get("patient_id") or ""), date_of_birth=str(body.get("date_of_birth") or ""), mobile=str(body.get("mobile") or ""), user=user)


@router.post("/registration")
def register(request: Request, body: dict = Body(...), user: dict = Depends(require("patients.create"))):
    _guard_mutation(request)
    _ready()
    return _out(registration.propose_register(user, body.get("fields") or {}, body.get("appointment"), source="reception-desk" if user["role"] != "admin" else "admin"))


@router.put("/patients/{pid}")
def update_patient(pid: str, request: Request, body: dict = Body(...),
                   user: dict = Depends(require("patients.update_demographics", "patients.update_contact", "patients.manage_status", any_of=True))):
    _guard_mutation(request)
    return _out(registration.propose_update(user, pid, body))


@router.get("/consultations")
def consultations(limit: int = 100, user: dict = Depends(require("clinical.write"))):
    """Portal consultations with their prescriptions and lab requests (doctor: own; Super Admin: all)."""
    import json as _json
    w, a = ("WHERE c.doctor_id=?", [user.get("doctor_id") or "-"]) if user["role"] == "doctor" else ("", [])
    rows = store.rows(f"""SELECT c.*, ap.patient_name, ap.appt_date, ap.appt_time FROM consultations c LEFT JOIN appointments ap USING(appointment_id)
                          {w} ORDER BY c.created_at DESC LIMIT ?""", a + [min(limit, 500)])
    for r in rows:
        for k in ("diagnoses", "prescriptions", "lab_requests"):
            r[k] = _json.loads(r[k] or "[]")
        r["referral"] = _json.loads(r["referral"]) if r["referral"] else None
    return {"items": rows}


# ---------------------------------------------------------------- role dashboards
@router.get("/clinical/catalogues")
def catalogues(user: dict = Depends(require("clinical.write"))):
    return clinical.catalogues()


@router.get("/home/doctor")
def doctor_home(user: dict = Depends(require("appointments.view_own"))):
    did = user.get("doctor_id")
    if not did:
        raise HTTPException(403, "This account is not linked to a doctor record.")
    today = date.today().isoformat()
    sc, sa = access.doctor_clause(did)
    av = scheduling.availability(did)
    ds = scheduling.day_slots(did, date.today(), av)
    return {"doctor": scheduling._dsum(scheduling.doctor(did)), "stats": scheduling.appointment_stats(user),
            "assigned_patients": q1(f"SELECT COUNT(*) FROM patient_index WHERE {sc}", tuple(sa)),
            "primary_patients": q1("SELECT COUNT(*) FROM patient_index WHERE primary_doctor_id=?", (did,)),
            "today": store.rows("SELECT * FROM appointments WHERE doctor_id=? AND appt_date=? AND status != 'Rescheduled' ORDER BY appt_time", (did, today)),
            "upcoming": store.rows("SELECT * FROM appointments WHERE doctor_id=? AND appt_date>? AND status IN ('Pending Confirmation','Confirmed') "
                                   "ORDER BY appt_date, appt_time LIMIT 15", (did, today)),
            "availability_today": {"working": ds["working"], "reason": ds.get("reason", ""), "free": ds.get("free", 0), "booked": ds.get("booked", 0),
                                   "hours": f"{av['start_time']}-{av['end_time']}" + (f", {av['evening']}" if av["evening"] else ""), "accepting": av["accepting"]},
            "leaves": scheduling.leaves(did, today),
            "history_stats": {"consultations": q1("SELECT COUNT(*) FROM medical_history WHERE doctor_id=?", (did,)),
                              "patients_seen": q1("SELECT COUNT(DISTINCT user_id) FROM medical_history WHERE doctor_id=?", (did,))}}


@router.get("/home/reception")
def reception_home(user: dict = Depends(require("appointments.view_all"))):
    today = date.today()
    board = scheduling.availability_board(today)
    return {"stats": scheduling.appointment_stats(user),
            "today": store.rows("SELECT * FROM appointments WHERE appt_date=? AND status != 'Rescheduled' ORDER BY appt_time", (today.isoformat(),)),
            "pending": store.rows("SELECT * FROM appointments WHERE status='Pending Confirmation' AND appt_date>=? ORDER BY appt_date, appt_time LIMIT 20",
                                  (today.isoformat(),)),
            "flagged": store.rows("SELECT * FROM appointments WHERE review_flag=1 AND status IN ('Pending Confirmation','Confirmed') ORDER BY appt_date LIMIT 20"),
            "available_now": [d for d in board if d["working"] and d["free"]][:12], "doctors_working_today": sum(1 for d in board if d["working"]),
            "my_activity": {"registrations": store.scalar("SELECT COUNT(*) FROM audit_log WHERE user_id=? AND operation='patient.register' AND result='success'",
                                                          (user["user_id"],)) or 0,
                            "bookings": store.scalar("SELECT COUNT(*) FROM appointments WHERE created_by=?", (user["username"],)) or 0},
            "registered_today": store.scalar("SELECT COUNT(*) FROM patient_intake WHERE substr(registered_at,1,10)=?", (today.isoformat(),)) or 0}
