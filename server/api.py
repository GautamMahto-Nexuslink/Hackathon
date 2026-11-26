"""REST API for the dashboard: patients, doctors (+ confirm-gated mutations), analytics, operations, search."""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from . import access, actions, analytics, auth, cache, clinical, doctor_admin as da, store
from .auth import require
from .hospital import REFERENCE_DATE, _conditions, norm_pid, policies, q, q1, status as db_status

router = APIRouter(prefix="/api")
SESSIONS: dict[str, Any] = {}       # live voice sessions by id (filled by app.py) - used to tell the model an action was confirmed


def _ready():
    if not db_status()["ready"]:
        raise HTTPException(503, "The hospital database is being prepared. Please retry in a minute.")


def _guard_mutation(request: Request):
    """CSRF defence for write endpoints (in addition to the SameSite=Strict session cookie): require the app's custom header,
    which a cross-site HTML form cannot send."""
    if request.headers.get("x-requested-with") != "aarogya-dashboard":
        raise HTTPException(403, "Missing X-Requested-With header.")


VIEW_PATIENTS = require("patients.view_all", "patients.view_authorized", "patients.view_basic", any_of=True)


def _page(page: int, size: int) -> tuple[int, int, int]:
    size = max(1, min(size, 200))
    page = max(1, page)
    return page, size, (page - 1) * size


# ---------------------------------------------------------------- meta / search / notifications
@router.get("/meta")
def meta(user: dict = Depends(require())):
    _ready()
    pol = policies()["general_information"]
    return cache.cached("meta", lambda: {
        "hospital": pol["hospital_name"], "reference_date": REFERENCE_DATE, "departments": da.departments(),
        "cities": [r["city"] for r in q("SELECT city, COUNT(*) n FROM patient_index GROUP BY city ORDER BY n DESC")],
        "states": [r["state"] for r in q("SELECT DISTINCT state FROM patient_index ORDER BY 1")],
        "blood_groups": [r["blood_group"] for r in q("SELECT DISTINCT blood_group FROM patient_index WHERE blood_group != '' ORDER BY 1")],
        "statuses": ["Active", "Inactive", "Deceased"], "genders": ["Male", "Female", "Other"],
        "blood_groups_valid": ["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"],
        "doctors": q("SELECT doctor_id, doctor_name, department, doctor_status FROM doctors ORDER BY doctor_name"),
        "range": analytics.data_range(), "synthetic": True,
    })


@router.get("/search")
def global_search(q_: str = Query("", alias="q"), user: dict = Depends(require())):
    _ready()
    s = q_.strip()
    if len(s) < 2:
        return {"patients": [], "doctors": []}
    like = f"%{s}%"
    pid = norm_pid(s) if re.search(r"\d", s) and re.match(r"(?i)^(pat)?\s*\d", s) else None
    scope, sargs = "", []
    if not auth.has(user, "patients.view_all"):
        if user["role"] == "doctor":
            scope, sargs = access.doctor_clause(user.get("doctor_id") or "-")
            scope = " AND " + scope
        elif not auth.has(user, "patients.view_basic"):
            scope = " AND 0"
    pts = q(f"""SELECT user_id, first_name || ' ' || last_name name, age, gender, city, patient_status FROM patient_index
               WHERE (user_id = ? OR (first_name || ' ' || last_name) LIKE ? OR replace(phone_number,' ','') LIKE ?){scope} ORDER BY user_id LIMIT 8""",
            (pid or "", like, f"%{s.replace(' ', '')}%", *sargs))
    docs = q("SELECT doctor_id, doctor_name, department, doctor_status FROM doctors WHERE doctor_id LIKE ? OR doctor_name LIKE ? OR specialization LIKE ? LIMIT 6",
             (like, like, like))
    return {"patients": pts, "doctors": docs}


@router.get("/notifications")
def notifications(user: dict = Depends(require())):
    _ready()
    items = []
    for a in actions.list_pending(user):
        items.append({"type": "pending", "title": a["preview"].get("summary", a["kind"]), "detail": f"Awaiting your confirmation ({a['action_id']})",
                      "action_id": a["action_id"]})
    for n in store.rows("SELECT * FROM notifications WHERE user_id=? AND read_at IS NULL ORDER BY id DESC LIMIT 30", (user["user_id"],)):
        items.append({"type": "warn" if n["kind"] in ("review", "reset", "approval") else "info", "title": n["title"], "detail": n["detail"],
                      "link": n["link"], "id": n["id"], "ts": n["created_at"], "personal": True})
    if user["role"] == "admin":
        ongoing = q("SELECT COUNT(*) n FROM admissions WHERE admission_status='Admitted (ongoing)'")[0]["n"]
        if ongoing:
            items.append({"type": "info", "title": f"{ongoing} patients currently admitted", "detail": "As of " + REFERENCE_DATE, "link": "#/operations"})
        leave = q("SELECT doctor_name FROM doctors WHERE doctor_status='On Leave'")
        if leave:
            items.append({"type": "warn", "title": f"{len(leave)} doctors on leave", "detail": ", ".join(d["doctor_name"] for d in leave), "link": "#/doctors"})
        pend = store.scalar("SELECT COUNT(*) FROM users WHERE status='pending_approval'")
        if pend:
            items.append({"type": "warn", "title": f"{pend} doctor registration(s) awaiting approval", "detail": "Users & roles", "link": "#/users"})
    return {"items": items, "unread": sum(1 for i in items if i.get("personal")) + sum(1 for i in items if i["type"] == "pending")}


@router.post("/notifications/read")
def notifications_read(request: Request, body: dict = Body(default={}), user: dict = Depends(require())):
    _guard_mutation(request)
    ids = [int(i) for i in (body.get("ids") or []) if str(i).isdigit()]
    if ids:
        store.execute(f"UPDATE notifications SET read_at=? WHERE user_id=? AND id IN ({','.join('?' * len(ids))})", [store.now_str(), user["user_id"], *ids])
    else:
        store.execute("UPDATE notifications SET read_at=? WHERE user_id=? AND read_at IS NULL", (store.now_str(), user["user_id"]))
    return {"ok": True}


# ---------------------------------------------------------------- dashboard
@router.get("/dashboard/overview")
def dashboard(grain: str = "month", user: dict = Depends(require("dashboard.hospital"))):
    _ready()
    grain = grain if grain in ("day", "month", "year") else "month"

    def run():
        ref = date.fromisoformat(REFERENCE_DATE)
        cur_from, prev_from, prev_to = (ref - timedelta(days=364)).isoformat(), (ref - timedelta(days=729)).isoformat(), (ref - timedelta(days=365)).isoformat()

        def window(sql_count: str) -> dict:
            cur = q1(sql_count, (cur_from, REFERENCE_DATE))
            prev = q1(sql_count, (prev_from, prev_to))
            return {"last_12_months": cur, "previous_12_months": prev, "change_pct": round(100 * (cur - prev) / prev, 1) if prev else None}

        st = {r["patient_status"]: r["n"] for r in q("SELECT patient_status, COUNT(*) n FROM patient_index GROUP BY 1")}
        cards = [
            {"key": "patients", "label": "Total registered patients", "value": sum(st.values()), "icon": "users",
             "compare": window("SELECT COUNT(*) FROM patient_index WHERE registration_date BETWEEN ? AND ?"), "compare_label": "new registrations"},
            {"key": "active", "label": "Active patients", "value": st.get("Active", 0), "icon": "activity", "definition": "Visited within the last 3 years."},
            {"key": "inactive", "label": "Inactive patients", "value": st.get("Inactive", 0), "icon": "pause", "definition": "No visit for more than 3 years."},
            {"key": "deceased", "label": "Deceased patients", "value": st.get("Deceased", 0), "icon": "heart-off",
             "compare": window("SELECT COUNT(*) FROM mortality_records WHERE date_of_death BETWEEN ? AND ?"), "compare_label": "deaths"},
            {"key": "visits", "label": "Total hospital visits", "value": q1("SELECT COUNT(*) FROM medical_history"), "icon": "clipboard",
             "compare": window("SELECT COUNT(*) FROM medical_history WHERE visit_date BETWEEN ? AND ?"), "compare_label": "visits"},
            {"key": "doctors", "label": "Total doctors", "value": q1("SELECT COUNT(*) FROM doctors"), "icon": "stethoscope",
             "definition": f"{q1('SELECT COUNT(*) FROM doctors WHERE doctor_status = ?', ('Active',))} active."},
            {"key": "admissions", "label": "Total admissions", "value": q1("SELECT COUNT(*) FROM admissions"), "icon": "bed",
             "compare": window("SELECT COUNT(*) FROM admissions WHERE admission_date BETWEEN ? AND ?"), "compare_label": "admissions"},
            {"key": "surgeries", "label": "Total surgeries", "value": q1("SELECT COUNT(*) FROM surgeries"), "icon": "scalpel",
             "compare": window("SELECT COUNT(*) FROM surgeries WHERE surgery_date BETWEEN ? AND ?"), "compare_label": "surgeries"},
        ]
        demo = analytics.section("demographics", {})
        reg = analytics.section("registrations", {})
        charts = {c["id"]: c for c in demo["charts"]}
        visits_tr = {}
        for g in ("day", "month", "year"):
            f = {"grain": g} if g != "day" else {"grain": "day", "date_from": (ref - timedelta(days=89)).isoformat(), "date_to": REFERENCE_DATE}
            if g == "month":
                f["date_from"] = (ref.replace(day=1) - timedelta(days=365 * 3)).isoformat()
            visits_tr[g] = analytics.section("visits", f)["charts"][0]
        v_all = analytics.section("visits", {})
        dep = analytics.section("departments", {})
        return {
            "reference_date": REFERENCE_DATE, "comparison_window": {"current": [cur_from, REFERENCE_DATE], "previous": [prev_from, prev_to]},
            "cards": cards,
            "patient_charts": [charts["gender"], charts["age"], charts["status"], next(c for c in reg["charts"] if c["id"] == "by_year"), charts["city"], charts["state"]],
            "visit_trends": visits_tr, "visit_kpis": v_all["kpis"],
            "visit_charts": [next(c for c in v_all["charts"] if c["id"] == "first_vs_returning"), next(c for c in dep["charts"] if c["id"] == "visits")],
            "recent": {
                "registrations": q("SELECT user_id, first_name || ' ' || last_name name, age, gender, city, registration_date d FROM patient_index ORDER BY registration_date DESC, user_id DESC LIMIT 6"),
                "visits": q("""SELECT m.user_id, p.first_name || ' ' || p.last_name name, m.visit_date d, m.visit_type, m.department, m.diagnosis FROM medical_history m
                               JOIN patient_index p USING(user_id) ORDER BY m.visit_date DESC, m.encounter_id DESC LIMIT 6"""),
                "admissions": q("""SELECT a.user_id, p.first_name || ' ' || p.last_name name, a.admission_date d, a.department, a.diagnosis, a.admission_status FROM admissions a
                                   JOIN patient_index p USING(user_id) ORDER BY a.admission_date DESC LIMIT 6"""),
                "surgeries": q("""SELECT s.user_id, p.first_name || ' ' || p.last_name name, s.surgery_date d, s.surgery_name, s.recovery_status FROM surgeries s
                                  JOIN patient_index p USING(user_id) ORDER BY s.surgery_date DESC LIMIT 6"""),
                "doctor_changes": [{"ts": a["ts"], "operation": a["operation"], "doctor_id": a["target_id"] or a["doctor_id"], "result": a["result"],
                                    "summary": (a["details"] or {}).get("summary") or (a["details"] or {}).get("preview"), "user": a.get("username")}
                                   for a in store.audit_entries(8, domain="doctor") if a["result"] in ("success", "failed")],
            },
        }
    return cache.cached(cache.key("dashboard", grain), run)


# ---------------------------------------------------------------- patients
def _patient_where(p: dict) -> tuple[str, list]:
    w, a = [], []
    s = (p.get("search") or "").strip()
    if s:
        like = f"%{s}%"
        pid = norm_pid(s) if re.match(r"(?i)^(pat)?\s*0*\d+$", s.replace(" ", "")) else None
        digits = re.sub(r"\D", "", s)
        cond = ["p.user_id LIKE ?", "(p.first_name || ' ' || p.last_name) LIKE ?", "p.email LIKE ?", "p.city LIKE ?", "p.primary_doctor_id LIKE ?",
                "p.primary_doctor_id IN (SELECT doctor_id FROM doctors WHERE doctor_name LIKE ?)"]
        args = [like, like, like, like, like, like]
        if pid:
            cond.insert(0, "p.user_id = ?")
            args.insert(0, pid)
        if len(digits) >= 4:
            cond.append("replace(p.phone_number, ' ', '') LIKE ?")
            args.append(f"%{digits}%")
        w.append("(" + " OR ".join(cond) + ")")
        a += args
    for key, col in (("gender", "gender"), ("blood_group", "blood_group"), ("status", "patient_status"), ("city", "city"), ("state", "state")):
        v = p.get(key)
        if v:
            vals = [x for x in str(v).split(",") if x]
            w.append(f"p.{col} IN ({','.join('?' * len(vals))})")
            a += vals
    if p.get("min_age") not in (None, ""):
        w.append("CAST(p.age AS INTEGER) >= ?")
        a.append(int(p["min_age"]))
    if p.get("max_age") not in (None, ""):
        w.append("CAST(p.age AS INTEGER) <= ?")
        a.append(int(p["max_age"]))
    if p.get("reg_from"):
        w.append("p.registration_date >= ?")
        a.append(p["reg_from"])
    if p.get("reg_to"):
        w.append("p.registration_date <= ?")
        a.append(p["reg_to"])
    if p.get("doctor"):
        w.append("p.primary_doctor_id = ?")
        a.append(p["doctor"])
    if p.get("department"):
        w.append("p.user_id IN (SELECT DISTINCT user_id FROM medical_history WHERE department = ?)")
        a.append(p["department"])
    if p.get("diagnosis"):
        w.append("p.user_id IN (SELECT DISTINCT user_id FROM medical_history WHERE diagnosis_code = ?)")
        a.append(p["diagnosis"])
    return ("WHERE " + " AND ".join(w)) if w else "", a


SORTS = {"id": "p.user_id", "name": "p.first_name, p.last_name", "age": "CAST(p.age AS INTEGER)", "registration": "p.registration_date", "city": "p.city"}


def _scoped_where(user: dict, params: dict) -> tuple[str, list]:
    """Role scope: doctors only their authorised patients; receptionists cannot filter by clinical attributes."""
    if not auth.has(user, "patients.view_all") and user["role"] != "doctor":
        params = {k: v for k, v in params.items() if k not in ("doctor", "department", "diagnosis")}
    W, a = _patient_where(params)
    if not auth.has(user, "patients.view_all") and user["role"] == "doctor":
        sc, sa = access.doctor_clause(user.get("doctor_id") or "-", "p")
        W = (W + " AND " if W else "WHERE ") + sc
        a = a + sa
    return W, a


@router.get("/patients")
def patients(request: Request, page: int = 1, page_size: int = 25, sort: str = "id", order: str = "asc", user: dict = Depends(VIEW_PATIENTS)):
    _ready()
    params = dict(request.query_params)
    page, size, off = _page(page, page_size)
    W, a = _scoped_where(user, params)
    total = q1(f"SELECT COUNT(*) FROM patient_index p {W}", tuple(a))
    col = SORTS.get(sort, "p.user_id")
    rows = q(f"""SELECT p.user_id, p.first_name || ' ' || p.last_name name, p.age, p.gender, p.blood_group, p.phone_number, p.city, p.state,
                 p.registration_date, p.patient_status, p.primary_doctor_id, d.doctor_name primary_doctor
                 FROM patient_index p LEFT JOIN doctors d ON d.doctor_id = p.primary_doctor_id {W}
                 ORDER BY {col} {'DESC' if order == 'desc' else 'ASC'}, p.user_id LIMIT ? OFFSET ?""", tuple(a) + (size, off))
    if not auth.has(user, "patients.view_all") and user["role"] != "doctor":
        rows = [{k: r[k] for k in ("user_id", "name", "age", "gender", "phone_number", "city", "state", "registration_date", "patient_status")} for r in rows]
    return {"total": total, "page": page, "page_size": size, "rows": rows,
            "scope": "all" if auth.has(user, "patients.view_all") else ("authorised" if user["role"] == "doctor" else "basic")}


@router.get("/patients/export")
def patients_export(request: Request, user: dict = Depends(require("patients.export"))):
    _ready()
    W, a = _patient_where(dict(request.query_params))
    rows = q(f"""SELECT p.user_id, p.first_name || ' ' || p.last_name name, p.age, p.gender, p.blood_group, p.city, p.state, p.registration_date,
                 p.patient_status, p.primary_doctor_id FROM patient_index p {W} ORDER BY p.user_id LIMIT 10000""", tuple(a))
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["patient_id", "name", "age", "gender", "blood_group", "city", "state", "registration_date", "status", "primary_doctor_id"])
    w.writerows([list(r.values()) for r in rows])
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=patients_filtered.csv"})


def _pid_or_404(pid: str) -> str:
    p = norm_pid(pid)
    if not p or not q1("SELECT 1 FROM patient_index WHERE user_id=?", (p,)):
        raise HTTPException(404, "Patient not found")
    return p


@router.get("/patients/{pid}")
def patient_profile(pid: str, user: dict = Depends(VIEW_PATIENTS)):
    _ready()
    p = _pid_or_404(pid)
    if not access.can_view_clinical(user, p):
        if not auth.has(user, "patients.view_basic"):
            access.require_clinical(user, p)
        from . import registration
        ctx = registration.booking_context(p)
        b = q("SELECT user_id, first_name, last_name, age, date_of_birth, gender, phone_number, email, city, state, postal_code, preferred_language, "
              "emergency_contact, registration_date, patient_status FROM patient_index WHERE user_id=?", (p,))[0]
        store.audit("patient.view_basic", "viewed", {}, user=user, domain="patient", target_id=p)
        return {"restricted": True, "patient": b, "appointments": ctx["appointments"],
                "note": "Basic identity, contact and appointment details only. Medical records are restricted to the treating doctor and the Super Admin."}
    store.audit("patient.view_clinical", "viewed", {}, user=user, domain="patient", target_id=p)
    row = q("""SELECT p.*, d.doctor_name primary_doctor_name, d.department primary_doctor_department FROM patient_index p
               LEFT JOIN doctors d ON d.doctor_id = p.primary_doctor_id WHERE p.user_id=?""", (p,))[0]
    conds = _conditions(p)
    chronic = [c for c in conds if c["type"] == "Chronic"]
    active = [c for c in chronic if not str(c["latest_status"]).startswith(("Resolved", "Fatal")) and row["patient_status"] != "Deceased"]
    stats = {
        "visits": q1("SELECT COUNT(*) FROM medical_history WHERE user_id=?", (p,)),
        "admissions": q1("SELECT COUNT(*) FROM admissions WHERE user_id=?", (p,)),
        "diagnoses": len(conds), "chronic_conditions": len(chronic),
        "current_medications": q1("SELECT COUNT(*) FROM medications WHERE user_id=? AND medication_status='Active'", (p,)),
        "surgeries": q1("SELECT COUNT(*) FROM surgeries WHERE user_id=?", (p,)),
        "abnormal_lab_results": q1("SELECT COUNT(*) FROM lab_reports WHERE user_id=? AND abnormal_flag != 'N'", (p,)),
        "latest_visit": q1("SELECT MAX(visit_date) FROM medical_history WHERE user_id=?", (p,)),
    }
    meds = q("SELECT medication_name, strength, frequency, reason_for_prescription, start_date FROM medications WHERE user_id=? AND medication_status='Active' ORDER BY start_date DESC", (p,))
    allergies = q("SELECT allergen, reaction, severity, current_status FROM patient_allergies WHERE user_id=?", (p,))
    death = q("SELECT * FROM mortality_records WHERE user_id=?", (p,))
    params = q("""SELECT parameter, unit, COUNT(*) n FROM lab_reports WHERE user_id=? AND result_value GLOB '[0-9]*' GROUP BY parameter, unit
                  HAVING n >= 2 ORDER BY n DESC""", (p,))
    summary = (f"{row['first_name']} {row['last_name']} has {stats['visits']} recorded visits between {row['registration_date']} and {stats['latest_visit']}, "
               f"{stats['admissions']} admission(s) and {stats['surgeries']} operation(s). "
               + (f"Chronic conditions: {', '.join(c['diagnosis'] for c in chronic)}. " if chronic else "No chronic condition recorded. ")
               + (f"Currently active: {', '.join(c['diagnosis'] for c in active)}. " if active else "")
               + (f"Deceased on {death[0]['date_of_death']} ({death[0]['primary_cause']})." if death else f"Status: {row['patient_status']}."))
    return {"patient": row, "stats": stats, "conditions": conds, "active_conditions": [c["diagnosis"] for c in active], "current_medications": meds,
            "allergies": allergies, "death": death[0] if death else None, "trend_parameters": params, "summary": summary,
            "portal_consultations": clinical.consultations_for(p), "intake": clinical.intake_for(p),
            "appointments": store.rows("SELECT * FROM appointments WHERE patient_id=? ORDER BY appt_date DESC, appt_time DESC LIMIT 20", (p,)),
            "note": "Synthetic record - not real patient data and not clinical advice."}


@router.get("/patients/{pid}/timeline")
def patient_timeline(pid: str, year: str = "", department: str = "", visit_type: str = "", user: dict = Depends(VIEW_PATIENTS)):
    _ready()
    p = _pid_or_404(pid)
    access.require_clinical(user, p)
    w, a = ["user_id=?"], [p]
    if year:
        w.append("substr(visit_date,1,4)=?")
        a.append(year)
    if department:
        w.append("department=?")
        a.append(department)
    if visit_type:
        w.append("visit_type=?")
        a.append(visit_type)
    enc = q(f"""SELECT encounter_id, visit_date d, visit_type, department, diagnosis, diagnosis_code, diagnosis_category, condition_status, treatment_plan,
                admission_id FROM medical_history WHERE {' AND '.join(w)} ORDER BY visit_date, encounter_id""", tuple(a))
    srg = {r["encounter_id"]: r for r in q("SELECT encounter_id, surgery_name, surgery_date, complications FROM surgeries WHERE user_id=?", (p,))}
    changes = {}
    for r in q("""SELECT encounter_id, medication_name, medication_status, status_reason, end_date FROM medications
                  WHERE user_id=? AND medication_status IN ('Changed','Discontinued') AND status_reason != ''""", (p,)):
        changes.setdefault(r["end_date"], []).append(f"{r['medication_name']}: {r['status_reason']}")
    seen, events = set(), []
    for e in enc:
        tags = []
        if e["condition_status"] in ("Newly diagnosed",) or (e["diagnosis_code"] not in seen and e["diagnosis_category"] != "Preventive"):
            tags.append("new_diagnosis")
        if e["admission_id"]:
            tags.append("admission")
        if e["encounter_id"] in srg:
            tags.append("surgery")
        if e["condition_status"] == "Fatal":
            tags.append("death")
        seen.add(e["diagnosis_code"])
        ev = dict(e, tags=tags, surgery=srg.get(e["encounter_id"]), medication_changes=changes.get(e["d"], []))
        events.append(ev)
    years = {}
    for ev in events:
        years.setdefault(ev["d"][:4], []).append(ev)
    filters = {"years": sorted({r["y"] for r in q("SELECT DISTINCT substr(visit_date,1,4) y FROM medical_history WHERE user_id=?", (p,))}),
               "departments": [r["department"] for r in q("SELECT DISTINCT department FROM medical_history WHERE user_id=? ORDER BY 1", (p,))],
               "visit_types": [r["visit_type"] for r in q("SELECT DISTINCT visit_type FROM medical_history WHERE user_id=? ORDER BY 1", (p,))]}
    return {"patient_id": p, "years": [{"year": y, "events": years[y]} for y in sorted(years)], "count": len(events), "filters": filters}


PATIENT_SECTIONS = {
    "history": ("medical_history", "visit_date DESC, encounter_id DESC", "encounter_id, visit_date, visit_type, department, chief_complaint, diagnosis, diagnosis_code, "
                "disease_severity, condition_status, blood_pressure, heart_rate, temperature, oxygen_saturation, weight, doctor_id, treatment_plan, clinical_notes, follow_up_date"),
    "prescriptions": ("medications", "start_date DESC", "prescription_id, medication_name, generic_name, strength, dosage, frequency, route, start_date, end_date, "
                      "medication_status, status_reason, reason_for_prescription, prescribed_by_doctor_id"),
    "labs": ("lab_reports", "test_date DESC, report_id, parameter", "report_id, test_date, test_name, parameter, result_value, unit, reference_range, abnormal_flag, interpretation, "
             "report_status, ordered_by_doctor_id"),
    "admissions": ("admissions", "admission_date DESC", "*"),
    "surgeries": ("surgeries", "surgery_date DESC", "*"),
    "imaging": ("imaging_reports", "study_date DESC", "imaging_id, study_date, modality, body_part, study_name, indication, findings, impression, radiologist_id, report_status"),
    "allergies": ("patient_allergies", "diagnosis_date DESC", "allergy_id, allergen, allergy_type, reaction, severity, diagnosis_date, current_status"),
    "vaccinations": ("vaccination_records", "vaccination_date DESC", "vaccination_id, vaccination_date, vaccine_name, dose, age_at_vaccination, route_site, source, adverse_event"),
    "family": ("family_history", "relationship", "relationship, condition, age_at_diagnosis, notes"),
    "billing": ("billing_records", "invoice_date DESC", "invoice_id, invoice_date, services, gross_amount, discount, insurance_covered, patient_payable, amount_paid, "
                "outstanding_balance, payment_status, payment_method, claim_id"),
    "claims": ("insurance_claims", "claim_date DESC", "claim_id, claim_date, insurance_provider, claim_type, claimed_amount, approved_amount, claim_status, rejection_reason, settlement_date"),
    "notes": ("clinical_notes", "note_date DESC", "doc"),
    "procedures": ("patient_procedures", "procedure_date DESC", "procedure_date, procedure_name, department, indication, outcome, notes"),
    "family_members": ("patient_relationships", "relationship", "related_user_id, relationship, notes"),
}


@router.get("/patients/{pid}/records/{section}")
def patient_records(pid: str, section: str, page: int = 1, page_size: int = 25, search: str = "", flag: str = "", year: str = "",
                    user: dict = Depends(VIEW_PATIENTS)):
    _ready()
    p = _pid_or_404(pid)
    access.require_clinical(user, p)
    if section == "diagnoses":
        return {"rows": _conditions(p), "total": None}
    if section not in PATIENT_SECTIONS:
        raise HTTPException(404, "Unknown section")
    table, order, cols = PATIENT_SECTIONS[section]
    page, size, off = _page(page, page_size)
    w, a = ["user_id=?"], [p]
    if search and section in ("history", "prescriptions", "labs", "imaging"):
        col = {"history": "diagnosis", "prescriptions": "medication_name", "labs": "test_name || ' ' || parameter", "imaging": "study_name"}[section]
        w.append(f"{col} LIKE ?")
        a.append(f"%{search}%")
    if flag and section == "labs":
        w.append("abnormal_flag != 'N'" if flag == "abnormal" else "abnormal_flag = ?")
        if flag != "abnormal":
            a.append(flag)
    if year:
        date_col = order.split()[0]
        w.append(f"substr({date_col},1,4)=?")
        a.append(year)
    W = " AND ".join(w)
    total = q1(f"SELECT COUNT(*) FROM {table} WHERE {W}", tuple(a))
    rows = q(f"SELECT {cols} FROM {table} WHERE {W} ORDER BY {order} LIMIT ? OFFSET ?", tuple(a) + (size, off))
    if section == "notes":
        rows = [json.loads(r["doc"]) for r in rows]
    if section == "admissions":
        ds = {r["admission_id"]: json.loads(r["doc"]) for r in q("SELECT admission_id, doc FROM discharge_summaries WHERE user_id=?", (p,))}
        for r in rows:
            r["discharge_summary"] = ds.get(r["admission_id"])
    if section == "family_members":
        for r in rows:
            r["name"] = q1("SELECT first_name || ' ' || last_name FROM patient_index WHERE user_id=?", (r["related_user_id"],))
    names = cache.cached("doc_names_only", lambda: {r["doctor_id"]: r["doctor_name"] for r in q("SELECT doctor_id, doctor_name FROM doctors")})
    for r in rows:
        for k in ("doctor_id", "prescribed_by_doctor_id", "ordered_by_doctor_id", "surgeon_id", "attending_doctor_id", "radiologist_id", "anesthesiologist_id"):
            if r.get(k):
                r[k.replace("_id", "_name") if k != "doctor_id" else "doctor_name"] = names.get(r[k], "")
    return {"rows": rows, "total": total, "page": page, "page_size": size}


@router.get("/patients/{pid}/trend")
def patient_trend(pid: str, parameter: str, user: dict = Depends(VIEW_PATIENTS)):
    _ready()
    p = _pid_or_404(pid)
    access.require_clinical(user, p)
    if parameter == "Blood pressure":
        rows = q("SELECT substr(recorded_at,1,10) d, systolic_bp s, diastolic_bp di FROM vital_signs WHERE user_id=? AND systolic_bp != '' ORDER BY recorded_at", (p,))
        return {"parameter": "Blood pressure", "unit": "mmHg", "reference_range": "Normal below 120/80 (synthetic reference)",
                "points": [{"date": r["d"], "value": float(r["s"]), "value2": float(r["di"])} for r in rows]}
    rows = q("""SELECT test_date d, result_value v, unit, reference_range, abnormal_flag f, interpretation FROM lab_reports
                WHERE user_id=? AND parameter=? AND result_value GLOB '[0-9]*' ORDER BY test_date""", (p, parameter))
    pts = []
    for r in rows:
        try:
            pts.append({"date": r["d"], "value": float(r["v"]), "flag": r["f"], "interpretation": r["interpretation"]})
        except ValueError:
            continue
    return {"parameter": parameter, "unit": rows[0]["unit"] if rows else "", "reference_range": rows[-1]["reference_range"] if rows else "", "points": pts}


# ---------------------------------------------------------------- doctors
@router.get("/doctors")
def doctors(search: str = "", department: str = "", specialization: str = "", status: str = "", day: str = "", min_exp: str = "", max_exp: str = "",
            surgeons: str = "", page: int = 1, page_size: int = 25, sort: str = "doctor_id", order: str = "asc", user: dict = Depends(require("doctors.view"))):
    _ready()
    w, a = [], []
    if search:
        w.append("(doctor_id LIKE ? OR doctor_name LIKE ? OR specialization LIKE ? OR department LIKE ?)")
        a += [f"%{search}%"] * 4
    for val, col in ((department, "department"), (specialization, "specialization"), (status, "doctor_status")):
        if val:
            vals = val.split(",")
            w.append(f"{col} IN ({','.join('?' * len(vals))})")
            a += vals
    if day:
        w.append("availability_days LIKE ?")
        a.append(f"%{day[:3].title()}%")
    if min_exp:
        w.append("CAST(experience_years AS INTEGER) >= ?")
        a.append(int(min_exp))
    if max_exp:
        w.append("CAST(experience_years AS INTEGER) <= ?")
        a.append(int(max_exp))
    if surgeons == "1":
        w.append("performs_surgery = 'Yes'")
    W = ("WHERE " + " AND ".join(w)) if w else ""
    page, size, off = _page(page, page_size)
    col = sort if sort in ("doctor_id", "doctor_name", "department", "specialization", "doctor_status") else (
        "CAST(experience_years AS INTEGER)" if sort == "experience" else ("CAST(consultation_fee AS INTEGER)" if sort == "fee" else "doctor_id"))
    total = q1(f"SELECT COUNT(*) FROM doctors {W}", tuple(a))
    rows = q(f"SELECT * FROM doctors {W} ORDER BY {col} {'DESC' if order == 'desc' else 'ASC'}, doctor_id LIMIT ? OFFSET ?", tuple(a) + (size, off))
    return {"total": total, "page": page, "page_size": size, "rows": rows,
            "counts": {r["doctor_status"]: r["n"] for r in q("SELECT doctor_status, COUNT(*) n FROM doctors GROUP BY 1")}}


@router.get("/doctors/options")
def doctor_options(user: dict = Depends(require("doctors.view"))):
    _ready()
    return da.form_options()


@router.get("/doctors/{doctor_id}")
def doctor_detail(doctor_id: str, user: dict = Depends(require("doctors.manage"))):
    _ready()
    d = da.get_doctor(doctor_id)
    if not d:
        raise HTTPException(404, "Doctor not found")

    def run():
        did = d["doctor_id"]
        yr = q("SELECT substr(visit_date,1,4) k, COUNT(*) n FROM medical_history WHERE doctor_id=? GROUP BY k ORDER BY k", (did,))
        return {"stats": {"patients": q1("SELECT COUNT(DISTINCT user_id) FROM medical_history WHERE doctor_id=?", (did,)),
                          "consultations": q1("SELECT COUNT(*) FROM medical_history WHERE doctor_id=?", (did,)),
                          "admissions": q1("SELECT COUNT(*) FROM admissions WHERE attending_doctor_id=?", (did,)),
                          "surgeries": q1("SELECT COUNT(*) FROM surgeries WHERE surgeon_id=?", (did,)),
                          "prescriptions": q1("SELECT COUNT(*) FROM medications WHERE prescribed_by_doctor_id=?", (did,)),
                          "primary_doctor_for": q1("SELECT COUNT(*) FROM patient_index WHERE primary_doctor_id=?", (did,))},
                "consultations_by_year": analytics.chart("by_year", "Consultations by year", "bar", [r["k"] for r in yr],
                                                         [analytics.ds("Consultations", [r["n"] for r in yr])], "Encounters with this doctor."),
                "top_diagnoses": q("""SELECT diagnosis, COUNT(*) n FROM medical_history WHERE doctor_id=? AND diagnosis_category != 'Preventive'
                                      GROUP BY diagnosis ORDER BY n DESC LIMIT 8""", (did,)),
                "upcoming_operations": q("""SELECT operation_date, operation_start_time, operation_end_time, operation_type, operation_theatre_id, schedule_status
                                            FROM operation_schedule WHERE doctor_id=? AND record_type='Future' ORDER BY operation_date LIMIT 10""", (did,)),
                "dependencies": da.dependencies(did)}
    acct = store.row("SELECT user_id, username, status, email_verified, last_login_at FROM users WHERE doctor_id=?", (d["doctor_id"],))
    return {"doctor": d, **cache.cached(cache.key("doctor_detail", d["doctor_id"]), run), "account": acct,
            "note": "Workload figures are counts, not quality or performance indicators."}


@router.post("/doctors")
def propose_add(request: Request, body: dict = Body(...), user: dict = Depends(require("doctors.manage"))):
    _ready()
    _guard_mutation(request)
    return da.propose_add(body, origin="ui", user=user)


@router.put("/doctors/{doctor_id}")
def propose_update(doctor_id: str, request: Request, body: dict = Body(...), user: dict = Depends(require("doctors.manage"))):
    _ready()
    _guard_mutation(request)
    return da.propose_update(doctor_id, body, origin="ui", user=user)


@router.delete("/doctors/{doctor_id}")
def propose_remove(doctor_id: str, request: Request, mode: str = "auto", user: dict = Depends(require("doctors.manage"))):
    _ready()
    _guard_mutation(request)
    return da.propose_remove(doctor_id, mode=mode if mode in ("auto", "deactivate", "delete") else "auto", origin="ui", user=user)


@router.post("/actions/{action_id}/confirm")
async def confirm_action(action_id: str, request: Request, user: dict = Depends(require())):
    """The only way any pending change is executed: an explicit click by the signed-in user who prepared it (or a Super Admin)."""
    _ready()
    _guard_mutation(request)
    import asyncio
    res = await asyncio.to_thread(actions.confirm, action_id, user, "ui-click")
    a = actions.get(action_id)
    bridge = SESSIONS.get(a["session_id"]) if a else None
    if bridge and res.get("ok") and not res.get("already_executed"):
        bridge.push("text", f"(System: the user clicked CONFIRM on screen for {action_id}. It was executed: "
                            f"{json.dumps(res['result'], ensure_ascii=False)}. Tell the user in one short sentence in their language.)")
    elif bridge and not res.get("ok"):
        bridge.push("text", f"(System: the user clicked CONFIRM for {action_id} but it failed: {res.get('error')}. Explain briefly.)")
    if res.get("forbidden"):
        raise HTTPException(403, res["error"])
    return res


@router.post("/actions/{action_id}/cancel")
async def cancel_action(action_id: str, request: Request, user: dict = Depends(require())):
    _ready()
    _guard_mutation(request)
    res = actions.cancel(action_id, user, origin="ui-click")
    a = actions.get(action_id)
    bridge = SESSIONS.get(a["session_id"]) if a else None
    if bridge and res.get("ok"):
        bridge.push("text", f"(System: the user clicked CANCEL for {action_id}; nothing was changed. Acknowledge briefly.)")
    if res.get("forbidden"):
        raise HTTPException(403, res["error"])
    return res


@router.get("/actions/pending")
def pending_actions(session_id: str = "", user: dict = Depends(require())):
    return {"items": actions.list_pending(user, session_id or None)}


@router.get("/actions/{action_id}")
def action_detail(action_id: str, user: dict = Depends(require())):
    a = actions.get(action_id)
    if not a or (a.get("user_id") != user["user_id"] and user["role"] != "admin"):
        raise HTTPException(404, "Unknown action")
    return actions.public(a)


@router.get("/audit")
def audit(limit: int = 100, domain: str = "", mine: str = "", user_id: str = "",
          user: dict = Depends(require("audit.view_all", "audit.view_own", any_of=True))):
    own = not auth.has(user, "audit.view_all") or mine == "1"
    who = user["user_id"] if own else (user_id.strip() or None)
    return {"items": store.audit_entries(min(limit, 500), user_id=who, domain=domain or None), "scope": "own" if own else "all"}


# ---------------------------------------------------------------- analytics
@router.get("/analytics/range")
def analytics_range(user: dict = Depends(require("analytics.view"))):
    _ready()
    return analytics.data_range()


@router.get("/analytics/drill")
def analytics_drill(kind: str, key: str, request: Request, user: dict = Depends(require("analytics.view"))):
    _ready()
    f = {k: v for k, v in request.query_params.items() if k not in ("kind", "key")}
    return analytics.drill(kind, key, f)


@router.get("/analytics/{name}")
def analytics_section(name: str, request: Request, user: dict = Depends(require("analytics.view"))):
    _ready()
    try:
        return analytics.section(name, dict(request.query_params))
    except KeyError:
        raise HTTPException(404, f"Unknown analytics section '{name}'") from None


# ---------------------------------------------------------------- operations
@router.get("/operations")
def operations(user: dict = Depends(require("operations.view"))):
    _ready()

    def run():
        ref = date.fromisoformat(REFERENCE_DATE)
        pol = policies()["general_information"]
        return {
            "reference_date": REFERENCE_DATE,
            "current_admissions": q("""SELECT a.admission_id, a.user_id, p.first_name || ' ' || p.last_name name, a.admission_date, a.department, a.diagnosis,
                                       a.ward_type, a.icu_stay, d.doctor_name FROM admissions a JOIN patient_index p USING(user_id)
                                       LEFT JOIN doctors d ON d.doctor_id = a.attending_doctor_id WHERE a.admission_status='Admitted (ongoing)' ORDER BY a.admission_date"""),
            "upcoming_operations": q("""SELECT o.schedule_id, o.operation_date, o.operation_start_time, o.operation_end_time, o.operation_type, o.doctor_name, o.specialization,
                                        o.operation_theatre_id, o.schedule_status, o.user_id FROM operation_schedule o
                                        WHERE o.record_type='Future' AND o.schedule_status='Scheduled' ORDER BY o.operation_date, o.operation_start_time LIMIT 60"""),
            "operations_by_status": {r["schedule_status"]: r["n"] for r in q("SELECT schedule_status, COUNT(*) n FROM operation_schedule GROUP BY 1")},
            "last_30_days": {"completed_operations": q1("SELECT COUNT(*) FROM operation_schedule WHERE schedule_status='Completed' AND operation_date > ?",
                                                        ((ref - timedelta(days=30)).isoformat(),)),
                             "admissions": q1("SELECT COUNT(*) FROM admissions WHERE admission_date > ?", ((ref - timedelta(days=30)).isoformat(),)),
                             "visits": q1("SELECT COUNT(*) FROM medical_history WHERE visit_date > ?", ((ref - timedelta(days=30)).isoformat(),))},
            "theatres": [{"id": k, "name": v["name"], "allocation": v["weekly_allocation"]} for k, v in pol["operation_theatres"].items()],
            "doctors_unavailable": q("SELECT doctor_id, doctor_name, department, doctor_status FROM doctors WHERE doctor_status != 'Active' ORDER BY doctor_status, doctor_name"),
            "claims": {r["claim_status"]: {"count": r["n"], "claimed": round(r["c"] or 0)} for r in
                       q("SELECT claim_status, COUNT(*) n, SUM(CAST(claimed_amount AS REAL)) c FROM insurance_claims GROUP BY 1")},
            "outstanding": q("SELECT COUNT(*) invoices, ROUND(SUM(CAST(outstanding_balance AS REAL))) amount FROM billing_records WHERE CAST(outstanding_balance AS REAL) > 0")[0],
            "staff": q("SELECT role, COUNT(*) n, SUM(employment_status='Active') active FROM staff GROUP BY role ORDER BY n DESC"),
            "beds": pol["beds"], "visiting_hours": pol["visiting_hours"], "operating_hours": pol["operating_hours"],
        }
    return cache.cached("operations", run)
