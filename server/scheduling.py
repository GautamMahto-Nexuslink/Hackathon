"""Doctor availability, appointment slots, appointments and explainable doctor allocation.

Availability = the doctor's OPD days/hours from doctors.csv (dataset) + overrides the doctor/admin saved in
app_state.db (working days, hours, break, slot length, accepting bookings) - leave days - booked appointments -
booked operation-theatre sessions. A slot can hold one active appointment (enforced by a unique index too).

Allocation never diagnoses. The reported reason for the visit is only mapped to a department for assessment
(explicit keyword rules, then the symptom lists in diagnoses.csv), red-flag phrases trigger the hospital's
emergency protocol instead of an OPD slot, and every recommendation carries a plain-language reason.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from typing import Any

from . import actions, auth, store
from .hospital import norm_pid, policies, q, q1

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
ACTIVE = ("Pending Confirmation", "Confirmed", "Patient Arrived", "In Consultation", "Completed")
OPEN = ("Pending Confirmation", "Confirmed")
STATUSES = ["Pending Confirmation", "Confirmed", "Patient Arrived", "In Consultation", "Completed", "Cancelled", "No Show", "Rescheduled"]
APPT_TYPES = ["New consultation", "Follow-up", "Referral", "Walk-in"]
SOURCES = ["reception-desk", "ai-voice-registration", "doctor-follow-up", "admin", "chat-assistant"]
NOT_BOOKABLE_DEPTS = {"Anesthesiology", "Radiology", "Emergency Medicine"}   # no routine OPD appointments


# ---------------------------------------------------------------- time helpers
def _min(t: str) -> int:
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def _hhmm(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


def norm_time(v: Any) -> str | None:
    s = str(v or "").strip().lower().replace(".", ":")
    m = re.match(r"^(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?$", s)
    if not m:
        return None
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").replace(".", "")
    if ap == "pm" and h < 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    return f"{h:02d}:{mi:02d}" if 0 <= h <= 23 and 0 <= mi <= 59 else None


def parse_date(v: Any) -> date | None:
    s = str(v or "").strip().lower()
    if not s:
        return None
    today = date.today()
    if s in ("today", "aaj"):
        return today
    if s in ("tomorrow", "kal"):
        return today + timedelta(days=1)
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d %B %Y", "%d %b %Y", "%B %d %Y", "%b %d %Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(s.replace(",", ""), fmt).date()
        except ValueError:
            continue
    return None


def now_local() -> datetime:
    return datetime.now()


# ---------------------------------------------------------------- doctors & availability
def doctor(doctor_id: str) -> dict | None:
    r = q("SELECT * FROM doctors WHERE doctor_id=?", (doctor_id,))
    return r[0] if r else None


def _days(s: str) -> list[str]:
    return [d.strip()[:3].title() for d in (s or "").split(",") if d.strip()[:3].title() in DAYS]


def availability(doctor_id: str) -> dict:
    d = doctor(doctor_id)
    if not d:
        raise ValueError(f"Unknown doctor {doctor_id}.")
    base = {"doctor_id": doctor_id, "working_days": _days(d["availability_days"]), "start_time": d["consultation_start_time"],
            "end_time": d["consultation_end_time"], "evening": d.get("evening_consultation") or "", "break_start": "", "break_end": "",
            "slot_minutes": store.setting_int("slot_minutes"), "accepting": True, "note": "", "source": "dataset (doctors.csv)"}
    o = store.row("SELECT * FROM doctor_availability WHERE doctor_id=?", (doctor_id,))
    if o:
        base.update({"working_days": _days(o["working_days"]), "start_time": o["start_time"], "end_time": o["end_time"], "evening": o["evening"] or "",
                     "break_start": o["break_start"] or "", "break_end": o["break_end"] or "", "slot_minutes": int(o["slot_minutes"] or base["slot_minutes"]),
                     "accepting": bool(o["accepting"]), "note": o["note"] or "", "source": f"updated {o['updated_at']} by {o['updated_by']}"})
    base["doctor_status"] = d["doctor_status"]
    base["doctor_name"] = d["doctor_name"]
    base["department"] = d["department"]
    base["specialization"] = d["specialization"]
    return base


def leaves(doctor_id: str, date_from: str | None = None, date_to: str | None = None) -> list[dict]:
    w, a = ["doctor_id=?", "status='active'"], [doctor_id]
    if date_from:
        w.append("date_to >= ?")
        a.append(date_from)
    if date_to:
        w.append("date_from <= ?")
        a.append(date_to)
    return store.rows(f"SELECT * FROM doctor_leaves WHERE {' AND '.join(w)} ORDER BY date_from", a)


def bookable(d: dict | None) -> tuple[bool, str]:
    if not d:
        return False, "Doctor not found."
    if d["doctor_status"] != "Active":
        return False, f"{d['doctor_name']} is {d['doctor_status']}."
    if d["department"] in NOT_BOOKABLE_DEPTS:
        return False, f"{d['department']} does not take OPD appointments."
    return True, ""


def _sessions(av: dict) -> list[tuple[int, int]]:
    out = []
    if av["start_time"] and av["end_time"]:
        out.append((_min(av["start_time"]), _min(av["end_time"])))
    m = re.match(r"^(\d{2}:\d{2})-(\d{2}:\d{2})$", av.get("evening") or "")
    if m:
        out.append((_min(m.group(1)), _min(m.group(2))))
    return out


def day_slots(doctor_id: str, day: date, av: dict | None = None, *, ignore_appointment: str | None = None) -> dict:
    """All slots of one day with availability and the reason a slot is not free."""
    d = doctor(doctor_id)
    ok, why = bookable(d)
    if not ok:
        return {"date": day.isoformat(), "working": False, "reason": why, "slots": []}
    av = av or availability(doctor_id)
    if not av["accepting"]:
        return {"date": day.isoformat(), "working": False, "reason": f"{d['doctor_name']} is not accepting bookings" + (f" ({av['note']})" if av["note"] else "."), "slots": []}
    wd = DAYS[day.weekday()]
    if wd not in av["working_days"]:
        return {"date": day.isoformat(), "working": False, "reason": f"No OPD on {day.strftime('%A')}s.", "slots": []}
    lv = leaves(doctor_id, day.isoformat(), day.isoformat())
    if lv:
        return {"date": day.isoformat(), "working": False, "reason": f"On leave ({lv[0]['reason'] or 'leave'}).", "slots": []}
    step = max(5, int(av["slot_minutes"]))
    brk = (_min(av["break_start"]), _min(av["break_end"])) if av.get("break_start") and av.get("break_end") else None
    booked = {r["appt_time"]: r for r in store.rows(
        f"SELECT appointment_id, appt_time, duration_min, patient_name, status FROM appointments WHERE doctor_id=? AND appt_date=? AND status IN ({','.join('?' * len(ACTIVE))})",
        [doctor_id, day.isoformat(), *ACTIVE]) if r["appointment_id"] != ignore_appointment}
    booked_iv = [(_min(t), _min(t) + int(r["duration_min"] or step)) for t, r in booked.items()]
    ots = [(_min(r["operation_start_time"]), _min(r["operation_end_time"])) for r in q(
        """SELECT operation_start_time, operation_end_time FROM operation_schedule WHERE doctor_id=? AND operation_date=? AND record_type='Future'
           AND schedule_status IN ('Scheduled','Emergency Slot (Reserved)') AND operation_start_time != ''""", (doctor_id, day.isoformat()))]
    now = now_local()
    out = []
    for s0, s1 in _sessions(av):
        t = s0
        while t + step <= s1:
            iv = (t, t + step)
            reason = ""
            if brk and iv[0] < brk[1] and iv[1] > brk[0]:
                reason = "break"
            elif any(iv[0] < b and iv[1] > a for a, b in booked_iv):
                reason = "booked"
            elif any(iv[0] < b and iv[1] > a for a, b in ots):
                reason = "operation theatre"
            elif day < now.date() or (day == now.date() and t <= now.hour * 60 + now.minute):
                reason = "past"
            out.append({"time": _hhmm(t), "available": not reason, "reason": reason})
            t += step
    return {"date": day.isoformat(), "working": True, "slot_minutes": step, "slots": out, "booked": len(booked),
            "free": sum(1 for s in out if s["available"])}


def next_available(doctor_id: str, start: date, days: int = 14, limit: int = 3, prefer_time: str | None = None) -> list[dict]:
    av = availability(doctor_id)
    out = []
    for i in range(days):
        day = start + timedelta(days=i)
        ds = day_slots(doctor_id, day, av)
        free = [s["time"] for s in ds["slots"] if s["available"]]
        if free:
            if prefer_time:
                free.sort(key=lambda t: abs(_min(t) - _min(prefer_time)))
            out.append({"date": day.isoformat(), "time": free[0], "free_slots": len(free)})
            if len(out) >= limit:
                break
    return out


def slot_check(doctor_id: str, day: date, t: str, *, ignore_appointment: str | None = None) -> str | None:
    """None if the slot is free and valid, otherwise why not."""
    window = store.setting_int("booking_window_days")
    if day < date.today():
        return "The appointment date is in the past."
    if day > date.today() + timedelta(days=window):
        return f"Appointments can be booked up to {window} days in advance (hospital policy)."
    ds = day_slots(doctor_id, day, ignore_appointment=ignore_appointment)
    if not ds["working"]:
        return ds["reason"]
    s = next((x for x in ds["slots"] if x["time"] == t), None)
    if not s:
        return f"{t} is not a slot start time for this doctor (slots every {ds['slot_minutes']} minutes within OPD hours)."
    if not s["available"]:
        return {"booked": "That slot is already booked.", "break": "That time is in the doctor's break.", "past": "That time has already passed.",
                "operation theatre": "The doctor is in the operation theatre then."}.get(s["reason"], "That slot is not available.")
    return None


# ---------------------------------------------------------------- triage & department routing (never a diagnosis)
EMERGENCY_TERMS = [
    "severe chest pain", "crushing chest pain", "chest pain with sweating", "heart attack", "cardiac arrest", "not breathing", "can't breathe", "cannot breathe",
    "unable to breathe", "severe breathing difficulty", "severe breathlessness", "choking", "unconscious", "unresponsive", "fainted and not waking",
    "stroke", "face drooping", "slurred speech", "sudden weakness", "paralysis", "seizure now", "convulsion", "fits now", "heavy bleeding",
    "bleeding heavily", "vomiting blood", "major accident", "road accident", "head injury", "severe burn", "burns", "poison", "overdose", "suicide",
    "suicidal", "snake bite", "shock", "anaphylaxis", "throat swelling",
    "behosh", "saans nahi", "saans nahi aa", "dil ka daura", "khoon beh", "zeher", "accident ho", "बेहोश", "सांस नहीं", "दिल का दौरा", "खून बह", "ज़हर",
]
DEPT_RULES: list[tuple[str, list[str]]] = [
    ("Cardiology", ["chest pain", "chest discomfort", "chest tightness", "palpitation", "heart", "blood pressure", "high bp", "bp high", " bp ", "bp check", "hypertension",
                    "cardiac", "seene", "seene mein dard", "dil", "ghabrahat", "सीने", "दिल"]),
    ("Endocrinology", ["diabetes", "sugar", "blood sugar", "thyroid", "hormone", "insulin", "madhumeh", "मधुमेह", "शुगर", "थायराइड"]),
    ("Pulmonology", ["cough", "breathless", "breathing problem", "asthma", "wheez", "tuberculosis", " tb ", "copd", "lung", "khansi", "saans", "खांसी", "सांस"]),
    ("Gastroenterology", ["stomach", "abdominal pain", "abdomen", "acidity", "gas", "vomit", "diarrh", "loose motion", "constipation", "liver", "jaundice",
                          "indigestion", "pet dard", "pet mein", "ulti", "dast", "पेट", "उल्टी", "दस्त", "पीलिया"]),
    ("Neurology", ["headache", "migraine", "numbness", "tingling", "dizziness", "vertigo", "epilepsy", "memory loss", "tremor", "chakkar", "sir dard",
                   "सिर दर्द", "चक्कर"]),
    ("Orthopedics", ["joint pain", "knee", "back pain", "fracture", "sprain", "bone", "shoulder pain", "neck pain", "hip pain", "arthritis", "ghutna",
                     "kamar dard", "haddi", "घुटना", "कमर दर्द", "हड्डी"]),
    ("Dermatology", ["skin", "rash", "itch", "acne", "pimple", "hair fall", "eczema", "psoriasis", "khujli", "daane", "त्वचा", "खुजली"]),
    ("ENT", ["ear", "nose", "throat", "sinus", "tonsil", "hearing", "sore throat", "kaan", "naak", "gala", "कान", "नाक", "गला"]),
    ("Ophthalmology", ["eye", "vision", "blurred", "cataract", "glaucoma", "aankh", "आंख", "आँख"]),
    ("Obstetrics & Gynecology", ["pregnan", "period", "menstrua", "gynae", "gynec", "pcos", "pcod", "white discharge", "garbh", "गर्भ", "माहवारी"]),
    ("Urology", ["urine", "urinary", "kidney stone", "prostate", "burning micturition", "peshab", "पेशाब"]),
    ("Nephrology", ["kidney disease", "kidney failure", "dialysis", "creatinine", "किडनी"]),
    ("Psychiatry", ["anxiety", "depression", "stress", "insomnia", "sleep problem", "panic", "mental", "tanav", "तनाव", "चिंता"]),
    ("Oncology", ["cancer", "tumour", "tumor", "chemotherapy", "chemo", "कैंसर"]),
    ("General Surgery", ["hernia", "piles", "haemorrhoid", "hemorrhoid", "gallstone", "appendix", "abscess", "lump", "बवासीर"]),
    ("General Medicine", ["fever", "cold", "flu", "weakness", "fatigue", "body ache", "general check", "checkup", "check-up", "bukhar", "kamzori",
                          "बुखार", "कमजोरी"]),
]
CONDITION_SYNONYMS = {"sugar": "diabetes", "madhumeh": "diabetes", "bp": "hypertension", "blood pressure": "hypertension", "thyroid": "thyroid",
                      "asthma": "asthma", "kidney": "kidney", "heart": "heart", "cholesterol": "lipid", "arthritis": "arthr", "migraine": "migraine"}


def triage(reason: str) -> dict | None:
    s = f" {(reason or '').lower()} "
    hit = next((t for t in EMERGENCY_TERMS if t in s), None)
    if not hit:
        return None
    ep = policies()["emergency_policies"]
    return {"emergency": True, "matched": hit, "level": "Red (immediate)",
            "message": f"The reported reason mentions '{hit}', which the hospital's triage policy treats as a possible emergency. Do not book an OPD slot: "
                       "send the patient to the Emergency Department now (triage within 5 minutes). Registration can be completed afterwards.",
            "protocol": ep["emergency_admission_process"], "triage_levels": ep["triage_levels"], "contacts": ep["emergency_contact"],
            "critical_pathways": ep["critical_patient_handling"]}


def classify_reason(reason: str, age: int | None = None) -> dict:
    s = f" {(reason or '').lower()} "
    for dept, words in DEPT_RULES:
        w = next((x for x in words if x in s), None)
        if w:
            out = {"department": dept, "matched": w.strip(), "method": "keyword",
                   "explanation": f"The reported reason mentions '{w.strip()}', which is assessed in {dept}."}
            break
    else:
        out = _catalog_match(s)
    fever = next((f for f in (" fever", "bukhar", "बुखार", "viral") if f in s), None)
    if out["department"] == "Neurology" and fever:     # headache / body ache with fever is a systemic illness, seen first in General Medicine
        out = {**out, "department": "General Medicine", "matched": fever.strip(),
               "explanation": f"The reported reason mentions '{out['matched']}' together with '{fever.strip()}'; fever with headache or body ache is assessed first in General Medicine."}
    if age is not None and age < 14 and out["department"] in ("General Medicine", "Pulmonology", "Gastroenterology", "Endocrinology", "Neurology",
                                                              "Dermatology", "Psychiatry", "Cardiology"):
        out = {**out, "department": "Pediatrics", "explanation": out["explanation"] + f" The patient is {age} years old, so Pediatrics assesses this first."}
    return out


def _catalog_match(s: str) -> dict:
    words = {w for w in re.findall(r"[a-z]{4,}", s)}
    best, score, sym = None, 0, ""
    for r in q('SELECT primary_department d, typical_symptoms t FROM diagnoses'):
        if r["d"] in NOT_BOOKABLE_DEPTS:
            continue
        for symptom in (r["t"] or "").lower().split(";"):
            sw = set(re.findall(r"[a-z]{4,}", symptom))
            n = len(sw & words)
            if n > score:
                best, score, sym = r["d"], n, symptom.strip()
    if best:
        return {"department": best, "matched": sym, "method": "symptom catalogue",
                "explanation": f"The reported reason resembles the symptom '{sym}' listed for conditions managed in {best} (diagnoses.csv)."}
    return {"department": "General Medicine", "matched": "", "method": "default",
            "explanation": "No specific department could be matched from the reported reason, so General Medicine (a physician) assesses first."}


# ---------------------------------------------------------------- patient context
def patient_brief(pid: str) -> dict | None:
    r = q("""SELECT user_id, first_name, last_name, date_of_birth, age, gender, phone_number, city, patient_status, primary_doctor_id,
             registration_date FROM patient_index WHERE user_id=?""", (pid,))
    return r[0] if r else None


def previous_conditions(pid: str) -> list[dict]:
    """Each condition with its latest encounter's department and treating doctor (dataset + portal consultations)."""
    seen: dict[str, dict] = {}
    for r in q("""SELECT diagnosis_code code, diagnosis, department, doctor_id, visit_date FROM medical_history WHERE user_id=? AND
                  diagnosis_category NOT IN ('Preventive') AND diagnosis_code NOT IN ('Z38.0') ORDER BY visit_date DESC""", (pid,)):
        cur = seen.get(r["code"])
        if cur is None:
            seen[r["code"]] = {**r, "last_visit": r["visit_date"], "visits": 1}
        else:
            cur["visits"] += 1
            if cur["department"] in NOT_BOOKABLE_DEPTS and r["department"] not in NOT_BOOKABLE_DEPTS:   # prefer the OPD doctor over the ER visit
                cur.update({"department": r["department"], "doctor_id": r["doctor_id"], "visit_date": r["visit_date"]})
    for c in store.rows("SELECT diagnoses, doctor_id, created_at FROM consultations WHERE patient_id=? ORDER BY created_at DESC", (pid,)):
        for dx in json.loads(c["diagnoses"] or "[]"):
            if dx.get("code") and dx["code"] not in seen:
                d = doctor(c["doctor_id"]) or {}
                seen[dx["code"]] = {"code": dx["code"], "diagnosis": dx.get("name"), "department": d.get("department"), "doctor_id": c["doctor_id"],
                                    "visit_date": c["created_at"][:10], "last_visit": c["created_at"][:10], "visits": 1}
    names = {r["doctor_id"]: r for r in q("SELECT doctor_id, doctor_name, specialization, doctor_status FROM doctors")}
    out = []
    for v in seen.values():
        dn = names.get(v["doctor_id"]) or {}
        out.append({"code": v["code"], "diagnosis": v["diagnosis"], "department": v["department"], "last_visit": v["last_visit"], "visits": v["visits"],
                    "doctor_id": v["doctor_id"], "doctor_name": dn.get("doctor_name"), "doctor_specialization": dn.get("specialization"),
                    "doctor_status": dn.get("doctor_status")})
    out.sort(key=lambda x: x["last_visit"], reverse=True)
    return out


def _match_condition(reason: str, conds: list[dict]) -> dict | None:
    s = (reason or "").lower()
    keys = {s2 for k, s2 in CONDITION_SYNONYMS.items() if k in s}
    for c in conds:
        name = (c["diagnosis"] or "").lower()
        main = re.split(r"[,(]", name)[0].strip()
        if (main and main in s) or any(k in name for k in keys) or any(len(w) > 5 and w in s for w in re.findall(r"[a-z]+", main)):
            return c
    return None


# ---------------------------------------------------------------- allocation
def _load(doctor_id: str, day: str) -> int:
    return store.scalar(f"SELECT COUNT(*) FROM appointments WHERE doctor_id=? AND appt_date=? AND status IN ({','.join('?' * len(ACTIVE))})",
                        [doctor_id, day, *ACTIVE]) or 0


def recommend(*, patient_id: str | None = None, reason: str = "", department: str | None = None, follow_up_code: str | None = None,
              preferred_date: str | None = None, preferred_time: str | None = None, preferred_doctor: str | None = None, age: int | None = None,
              emergency_override: bool = False) -> dict:
    """Explainable doctor + slot recommendation. Priority: previous treating doctor for the same condition -> same specialization ->
    same department -> alternative dates -> manual Super Admin intervention."""
    reason = (reason or "").strip()
    if not reason and not follow_up_code:
        return {"ok": False, "error": "The reason for the visit is required to recommend a department and doctor."}
    tri = None if emergency_override else triage(reason)
    if tri:
        return {"ok": True, "status": "emergency", **tri}
    day = parse_date(preferred_date) or date.today()
    if day < date.today():
        return {"ok": False, "error": "The preferred date is in the past."}
    pt = norm_time(preferred_time) if preferred_time else None
    pid = norm_pid(patient_id) if patient_id else None
    brief = patient_brief(pid) if pid else None
    if pid and not brief:
        return {"ok": False, "error": f"Patient {patient_id} not found."}
    if brief and brief["patient_status"] == "Deceased":
        return {"ok": False, "error": "This patient record is marked deceased; appointments cannot be booked."}
    if brief:
        age = int(brief["age"])
    conds = previous_conditions(pid) if pid else []
    cond = next((c for c in conds if c["code"] == follow_up_code), None) if follow_up_code else _match_condition(reason, conds)
    steps: list[str] = []
    prev_doc = None
    if cond:
        dept = cond["department"] if cond["department"] not in NOT_BOOKABLE_DEPTS else classify_reason(cond["diagnosis"], age)["department"]
        route = {"department": dept, "method": "previous condition",
                 "explanation": f"The visit is a follow-up for the previously recorded condition '{cond['diagnosis']}' ({cond['code']}), last seen in "
                                f"{cond['department']} on {cond['last_visit']}."}
        prev_doc = doctor(cond["doctor_id"]) if cond.get("doctor_id") else None
        visit_type = "Follow-up"
    else:
        route = classify_reason(reason, age)
        if department:
            route = {"department": department, "method": "selected", "explanation": f"Department {department} was selected by the user."}
        visit_type = "New consultation"
        if conds:
            steps.append("The reported reason does not match any previously recorded condition, so it is treated as a new problem rather than a "
                         "follow-up with the earlier doctor.")
    dept = route["department"]
    if dept not in policies()["general_information"]["departments"]:
        return {"ok": False, "error": f"Unknown department '{dept}'."}
    docs = q("SELECT * FROM doctors WHERE department=? AND doctor_status='Active' ORDER BY doctor_id", (dept,))
    if age is not None and age >= 1:
        docs = [d for d in docs if d["specialization"] != "Neonatologist"] or docs
    cands: list[tuple[int, dict, str]] = []
    if preferred_doctor:
        pd_ = doctor(preferred_doctor)
        if pd_:
            cands.append((0, pd_, "Doctor requested by the patient/receptionist."))
    if prev_doc:
        cands.append((1, prev_doc, f"Previous treating doctor for {cond['diagnosis']}."))
    if brief and brief.get("primary_doctor_id") and not prev_doc:
        pdoc = doctor(brief["primary_doctor_id"])
        if pdoc and pdoc["department"] == dept:
            cands.append((1, pdoc, "The patient's registered primary doctor, who works in the required department."))
    spec = prev_doc["specialization"] if prev_doc else None
    for d in docs:
        if spec and d["specialization"] == spec:
            cands.append((2, d, f"Same specialization ({spec}) as the previous doctor."))
        else:
            cands.append((3 if spec else 2, d, f"{d['specialization']} in {dept}."))
    seen, ordered = set(), []
    for tier, d, why in sorted(cands, key=lambda x: x[0]):
        if d["doctor_id"] in seen:
            continue
        seen.add(d["doctor_id"])
        ordered.append((tier, d, why))
    evaluated = []
    for tier, d, why in ordered:
        ok, block = bookable(d)
        if not ok:
            evaluated.append({"tier": tier, "doctor": _dsum(d), "why": why, "available_on_date": False, "blocked": block, "next_available": []})
            continue
        ds = day_slots(d["doctor_id"], day)
        free = [s["time"] for s in ds["slots"] if s["available"]]
        if pt:
            free.sort(key=lambda t: abs(_min(t) - _min(pt)))
        evaluated.append({"tier": tier, "doctor": _dsum(d), "why": why, "available_on_date": bool(free), "slot": free[0] if free else None,
                          "free_slots": len(free), "load": ds.get("booked", 0), "day_note": "" if ds["working"] else ds["reason"],
                          "next_available": [] if free else next_available(d["doctor_id"], day + timedelta(days=1), 14, 2, pt)})
    # pick: best tier with a slot on the requested date; within a tier the lighter appointment load, then the closest time
    on_date = [e for e in evaluated if e["available_on_date"]]
    on_date.sort(key=lambda e: (e["tier"], e["load"], abs(_min(e["slot"]) - _min(pt)) if pt else 0))
    rec, status_ = None, "ok"
    if prev_doc:
        pe = next((e for e in evaluated if e["doctor"]["doctor_id"] == prev_doc["doctor_id"]), None)
        if pe and not pe["available_on_date"]:
            steps.append(f"Previous doctor {prev_doc['doctor_name']}: " + (pe.get("blocked") or pe.get("day_note") or "no free slot on the requested date")
                         + (f"; next free {pe['next_available'][0]['date']} {pe['next_available'][0]['time']}." if pe["next_available"] else "."))
    if on_date:
        best = on_date[0]
        rec = {"doctor": best["doctor"], "date": day.isoformat(), "time": best["slot"], "tier": best["tier"], "why": best["why"]}
    else:
        later = [(e, n) for e in evaluated for n in e["next_available"][:1]]
        later.sort(key=lambda x: (x[1]["date"], x[0]["tier"]))
        if later:
            e, n = later[0]
            rec = {"doctor": e["doctor"], "date": n["date"], "time": n["time"], "tier": e["tier"], "why": e["why"]}
            status_ = "alternative_date"
            steps.append(f"No suitable doctor has a free slot on {day.isoformat()}; the earliest alternative is shown.")
        else:
            status_ = "manual"
    tier_text = {0: "Requested doctor", 1: "Previous treating doctor" if prev_doc else "Primary doctor", 2: "Qualified doctor in the same specialization"
                 if prev_doc else f"Doctor in {dept}", 3: f"Another doctor in {dept}"}
    reason_txt = ""
    if rec:
        reason_txt = f"{tier_text.get(rec['tier'], '')}: {rec['why']}"
        if prev_doc and rec["doctor"]["doctor_id"] != prev_doc["doctor_id"]:
            reason_txt += f" The previous doctor ({prev_doc['doctor_name']}) has no suitable slot for the requested time."
        reason_txt += f" Slot {rec['date']} {rec['time']}."
    return {
        "ok": True, "status": status_, "visit_type": visit_type, "route": route, "department": dept,
        "patient": {"patient_id": pid, "name": f"{brief['first_name']} {brief['last_name']}" if brief else None, "age": age} if pid or age is not None else None,
        "matched_condition": cond, "previous_conditions": [{k: c[k] for k in ("code", "diagnosis", "department", "last_visit", "doctor_name")} for c in conds[:8]],
        "previous_doctor": _dsum(prev_doc) if prev_doc else None, "recommendation": rec, "reason": reason_txt, "steps": steps,
        "alternatives": [{"doctor": e["doctor"], "slot_on_date": e.get("slot"), "next_available": e["next_available"], "why": e["why"],
                          "blocked": e.get("blocked") or e.get("day_note") or ""} for e in evaluated if not rec or e["doctor"]["doctor_id"] != rec["doctor"]["doctor_id"]][:8],
        "requested": {"date": day.isoformat(), "time": pt},
        "manual_message": "No qualified doctor has a free slot in the next 14 days. Escalate to the Super Admin for manual scheduling." if status_ == "manual" else "",
        "disclaimer": "This is a scheduling recommendation based on the reported reason, not a diagnosis.",
    }


def _dsum(d: dict | None) -> dict | None:
    if not d:
        return None
    return {k: d[k] for k in ("doctor_id", "doctor_name", "specialization", "department", "consultation_fee", "doctor_status")}


# ---------------------------------------------------------------- appointment proposals
def get_appointment(aid: str) -> dict | None:
    return store.row("SELECT * FROM appointments WHERE appointment_id=?", (aid,))


def _can_touch(user: dict, ap: dict, perm_all: str = "appointments.manage_all") -> bool:
    if auth.has(user, perm_all):
        return True
    if user["role"] == "doctor":
        return ap["doctor_id"] == user.get("doctor_id") and auth.has(user, "appointments.update_own")
    return user["role"] == "receptionist"


def validate_booking(patient_id: str, doctor_id: str, appt_date: str, appt_time: str, *, ignore_appointment: str | None = None,
                     new_patient: bool = False) -> tuple[dict, dict]:
    """Returns (clean, errors)."""
    err: dict[str, str] = {}
    pid = norm_pid(patient_id) if patient_id else None
    brief = None
    if not new_patient:
        brief = patient_brief(pid) if pid else None
        if not brief:
            err["patient_id"] = "Patient not found."
        elif brief["patient_status"] == "Deceased":
            err["patient_id"] = "This patient record is marked deceased."
    d = doctor(doctor_id or "")
    ok, why = bookable(d)
    if not ok:
        err["doctor_id"] = why
    day = parse_date(appt_date)
    t = norm_time(appt_time)
    if not day:
        err["appt_date"] = "Invalid appointment date."
    if not t:
        err["appt_time"] = "Invalid appointment time."
    if not err:
        why = slot_check(d["doctor_id"], day, t, ignore_appointment=ignore_appointment)
        if why:
            err["slot"] = why
        elif pid and not new_patient:
            clash = store.row(f"""SELECT appointment_id, doctor_name FROM appointments WHERE patient_id=? AND appt_date=? AND appt_time=? AND status IN
                                  ({','.join('?' * len(OPEN))}) AND appointment_id != ?""", [pid, day.isoformat(), t, *OPEN, ignore_appointment or ""])
            if clash:
                err["slot"] = f"The patient already has {clash['appointment_id']} with {clash['doctor_name']} at that time."
    clean = {"patient_id": pid, "patient": brief, "doctor": d, "appt_date": day.isoformat() if day else None, "appt_time": t,
             "duration_min": availability(d["doctor_id"])["slot_minutes"] if d else None}
    return clean, err


def _appt_rows(p: dict) -> list[dict]:
    return [{"label": k, "value": v} for k, v in p.items() if v not in (None, "")]


def propose_book(user: dict, *, patient_id: str, doctor_id: str, appt_date: str, appt_time: str, reason: str, appointment_type: str = "New consultation",
                 previous_diagnosis_code: str = "", previous_diagnosis: str = "", booking_source: str = "reception-desk", allocation_reason: str = "",
                 origin: str = "ui", session_id: str = "") -> dict:
    if not (reason or "").strip():
        return {"ok": False, "errors": {"reason": "The reason for the visit is required."}}
    if user["role"] == "doctor" and booking_source != "doctor-follow-up":
        return {"ok": False, "errors": {"_": "Doctors can only schedule follow-ups from a consultation."}}
    tri = triage(reason)
    if tri:
        return {"ok": False, "emergency": tri, "errors": {"reason": tri["message"]}}
    clean, err = validate_booking(patient_id, doctor_id, appt_date, appt_time)
    if err:
        return {"ok": False, "errors": err}
    d, b = clean["doctor"], clean["patient"]
    status_ = "Pending Confirmation" if booking_source == "doctor-follow-up" else "Confirmed"
    payload = {"patient_id": clean["patient_id"], "patient_name": f"{b['first_name']} {b['last_name']}", "doctor_id": d["doctor_id"],
               "doctor_name": d["doctor_name"], "department": d["department"], "appt_date": clean["appt_date"], "appt_time": clean["appt_time"],
               "duration_min": clean["duration_min"], "appointment_type": appointment_type if appointment_type in APPT_TYPES else "New consultation",
               "reason": reason.strip()[:300], "previous_diagnosis_code": previous_diagnosis_code or "", "previous_diagnosis": previous_diagnosis or "",
               "booking_source": booking_source if booking_source in SOURCES else "reception-desk", "status": status_,
               "allocation_reason": (allocation_reason or "")[:600]}
    warn = []
    same_day = store.row(f"SELECT appointment_id FROM appointments WHERE patient_id=? AND doctor_id=? AND appt_date=? AND status IN ({','.join('?' * len(OPEN))})",
                         [payload["patient_id"], d["doctor_id"], payload["appt_date"], *OPEN])
    if same_day:
        warn.append(f"The patient already has {same_day['appointment_id']} with this doctor on the same day.")
    if b["patient_status"] == "Inactive":
        warn.append("Patient status is Inactive (no visit for more than 3 years); it becomes Active after the visit is completed.")
    preview = {"title": "Confirm appointment", "summary": f"Book {payload['patient_name']} ({payload['patient_id']}) with {d['doctor_name']} on "
                                                          f"{payload['appt_date']} at {payload['appt_time']}",
               "fields": _appt_rows({"Patient": f"{payload['patient_name']} ({payload['patient_id']})", "Doctor": f"{d['doctor_name']} ({d['specialization']})",
                                     "Department": d["department"], "Date": payload["appt_date"], "Time": f"{payload['appt_time']} ({payload['duration_min']} min)",
                                     "Type": payload["appointment_type"], "Reason for visit": payload["reason"],
                                     "Previous diagnosis": f"{previous_diagnosis} ({previous_diagnosis_code})" if previous_diagnosis_code else "",
                                     "Consultation fee": f"₹{d['consultation_fee']}", "Status after confirmation": status_,
                                     "Why this doctor": payload["allocation_reason"]}),
               "warnings": warn}
    return actions.propose("appointment", "book", user, payload, preview, target_id=payload["patient_id"], origin=origin, session_id=session_id)


def insert_appointment(c, payload: dict, user: dict, *, rescheduled_from: str | None = None, reschedule_count: int = 0) -> str:
    """Insert inside an open app_state transaction (re-checks the slot)."""
    clash = c.execute(f"SELECT appointment_id FROM appointments WHERE doctor_id=? AND appt_date=? AND appt_time=? AND status IN ({','.join('?' * len(ACTIVE))})",
                      [payload["doctor_id"], payload["appt_date"], payload["appt_time"], *ACTIVE]).fetchone()
    if clash:
        raise ValueError(f"The slot {payload['appt_date']} {payload['appt_time']} was booked by someone else ({clash[0]}). Choose another slot.")
    aid = store.next_id(c, "appointments", "appointment_id", "APT", 6)
    now = store.now_str()
    c.execute("""INSERT INTO appointments (appointment_id, patient_id, patient_name, doctor_id, doctor_name, department, appt_date, appt_time, duration_min,
                 appointment_type, reason, previous_diagnosis_code, previous_diagnosis, booking_source, status, created_by, created_by_role, created_at,
                 confirmed_at, updated_at, rescheduled_from, reschedule_count, allocation_reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
              (aid, payload["patient_id"], payload["patient_name"], payload["doctor_id"], payload["doctor_name"], payload["department"], payload["appt_date"],
               payload["appt_time"], payload["duration_min"], payload["appointment_type"], payload["reason"], payload.get("previous_diagnosis_code", ""),
               payload.get("previous_diagnosis", ""), payload["booking_source"], payload["status"], user["username"], user["role"], now,
               now if payload["status"] == "Confirmed" else None, now, rescheduled_from, reschedule_count, payload.get("allocation_reason", "")))
    doc_user = store.user_for_doctor(payload["doctor_id"], c)
    if doc_user:
        store.notify([doc_user], "appointment", f"New appointment: {payload['patient_name']} ({payload['patient_id']})",
                     f"{payload['appt_date']} {payload['appt_time']} · {payload['appointment_type']} · {payload['reason'][:80]}",
                     f"#/appointments/{aid}", c=c)
    return aid


def _exec_book(a: dict, user: dict) -> dict:
    p = a["payload"]
    why = slot_check(p["doctor_id"], date.fromisoformat(p["appt_date"]), p["appt_time"])
    if why:
        raise ValueError(why)
    if not bookable(doctor(p["doctor_id"]))[0]:
        raise ValueError("The doctor is no longer available for bookings.")
    with store.tx() as c:
        aid = insert_appointment(c, p, user)
    return {"operation": "booked", "appointment_id": aid, "target_id": aid, **{k: p[k] for k in ("patient_id", "patient_name", "doctor_name", "appt_date",
                                                                                                    "appt_time", "department", "status")}}


def propose_reschedule(user: dict, appointment_id: str, *, appt_date: str, appt_time: str, doctor_id: str | None = None, reason: str = "",
                       origin: str = "ui", session_id: str = "") -> dict:
    ap = get_appointment(appointment_id)
    if not ap:
        return {"ok": False, "errors": {"_": "Appointment not found."}}
    if not _can_touch(user, ap) or user["role"] == "doctor":
        return {"ok": False, "forbidden": True, "errors": {"_": "You cannot reschedule this appointment."}}
    if ap["status"] not in OPEN:
        return {"ok": False, "errors": {"_": f"Only pending or confirmed appointments can be rescheduled (this one is {ap['status']})."}}
    new_doc = doctor_id or ap["doctor_id"]
    if new_doc != ap["doctor_id"] and not auth.has(user, "appointments.manage_all"):
        return {"ok": False, "forbidden": True, "errors": {"doctor_id": "Only the Super Admin can reassign an appointment to another doctor."}}
    maxr = store.setting_int("max_reschedules")
    if (ap["reschedule_count"] or 0) >= maxr and user["role"] != "admin":
        return {"ok": False, "errors": {"_": f"This appointment was already rescheduled {ap['reschedule_count']} times (policy allows {maxr}). "
                                              "A Super Admin can override."}}
    clean, err = validate_booking(ap["patient_id"], new_doc, appt_date, appt_time, ignore_appointment=appointment_id)
    if err:
        return {"ok": False, "errors": err}
    if clean["appt_date"] == ap["appt_date"] and clean["appt_time"] == ap["appt_time"] and new_doc == ap["doctor_id"]:
        return {"ok": False, "errors": {"_": "The new slot is the same as the current one."}}
    d = clean["doctor"]
    payload = {"appointment_id": appointment_id, "doctor_id": d["doctor_id"], "doctor_name": d["doctor_name"], "department": d["department"],
               "appt_date": clean["appt_date"], "appt_time": clean["appt_time"], "duration_min": clean["duration_min"], "note": reason[:200]}
    changes = [{"label": "Date", "old": ap["appt_date"], "new": clean["appt_date"]}, {"label": "Time", "old": ap["appt_time"], "new": clean["appt_time"]}]
    if new_doc != ap["doctor_id"]:
        changes.append({"label": "Doctor", "old": ap["doctor_name"], "new": d["doctor_name"]})
    preview = {"title": "Confirm reschedule" if new_doc == ap["doctor_id"] else "Confirm reassignment",
               "summary": f"Move {ap['appointment_id']} ({ap['patient_name']})", "changes": [c for c in changes if c["old"] != c["new"]],
               "warnings": [f"Reschedule {(ap['reschedule_count'] or 0) + 1} of {maxr} allowed by policy."],
               "note": "The current appointment is kept in the history with status Rescheduled; a new appointment ID is created."}
    return actions.propose("appointment", "reschedule", user, payload, preview, before=ap, target_id=appointment_id, origin=origin, session_id=session_id)


def _exec_reschedule(a: dict, user: dict) -> dict:
    p, before = a["payload"], a["before"]
    with store.tx() as c:
        cur = dict(c.execute("SELECT * FROM appointments WHERE appointment_id=?", (p["appointment_id"],)).fetchone() or {})
        if not cur or cur["status"] != before["status"] or cur["appt_date"] != before["appt_date"] or cur["appt_time"] != before["appt_time"]:
            raise ValueError("The appointment changed after this request was prepared. Please review it again.")
        why = slot_check(p["doctor_id"], date.fromisoformat(p["appt_date"]), p["appt_time"], ignore_appointment=p["appointment_id"])
        if why:
            raise ValueError(why)
        c.execute("UPDATE appointments SET status='Rescheduled', updated_at=?, notes=? WHERE appointment_id=?",
                  (store.now_str(), f"Moved to {p['appt_date']} {p['appt_time']}. {p.get('note', '')}".strip(), p["appointment_id"]))
        new = {**{k: cur[k] for k in ("patient_id", "patient_name", "appointment_type", "reason", "previous_diagnosis_code", "previous_diagnosis",
                                       "booking_source", "allocation_reason")},
               **{k: p[k] for k in ("doctor_id", "doctor_name", "department", "appt_date", "appt_time", "duration_min")}, "status": "Confirmed"}
        nid = insert_appointment(c, new, user, rescheduled_from=p["appointment_id"], reschedule_count=(cur["reschedule_count"] or 0) + 1)
        if cur["doctor_id"] != p["doctor_id"]:
            old_user = store.user_for_doctor(cur["doctor_id"], c)
            if old_user:
                store.notify([old_user], "appointment", f"Appointment reassigned: {cur['patient_name']}", f"{cur['appt_date']} {cur['appt_time']} moved to {p['doctor_name']}", "", c=c)
    return {"operation": "rescheduled", "appointment_id": nid, "previous_appointment_id": p["appointment_id"], "target_id": nid,
            "appt_date": p["appt_date"], "appt_time": p["appt_time"], "doctor_name": p["doctor_name"], "patient_name": cur["patient_name"]}


TRANSITIONS = {  # new status -> allowed current statuses
    "Confirmed": ("Pending Confirmation",), "Patient Arrived": ("Confirmed", "Pending Confirmation"), "In Consultation": ("Patient Arrived", "Confirmed"),
    "Completed": ("In Consultation", "Patient Arrived"), "No Show": ("Confirmed", "Pending Confirmation"), "Cancelled": ("Pending Confirmation", "Confirmed"),
}


def propose_status(user: dict, appointment_id: str, new_status: str, note: str = "", origin: str = "ui", session_id: str = "") -> dict:
    ap = get_appointment(appointment_id)
    if not ap:
        return {"ok": False, "errors": {"_": "Appointment not found."}}
    if new_status not in TRANSITIONS:
        return {"ok": False, "errors": {"status": f"Unsupported status. Allowed: {', '.join(TRANSITIONS)}."}}
    if ap["status"] not in TRANSITIONS[new_status]:
        return {"ok": False, "errors": {"status": f"Cannot change {ap['status']} → {new_status}."}}
    role = user["role"]
    if role == "doctor":
        if ap["doctor_id"] != user.get("doctor_id"):
            return {"ok": False, "forbidden": True, "errors": {"_": "This appointment belongs to another doctor."}}
        if new_status in ("Cancelled", "Confirmed"):
            return {"ok": False, "forbidden": True, "errors": {"_": "Cancellation and booking confirmation are handled by the reception desk."}}
    elif role == "receptionist":
        if new_status in ("In Consultation", "Completed"):
            return {"ok": False, "forbidden": True, "errors": {"_": "Only the treating doctor can start or complete a consultation."}}
        if new_status == "Cancelled" and store.setting("receptionist_can_cancel") != "1":
            return {"ok": False, "forbidden": True, "errors": {"_": "Receptionist cancellation is disabled in hospital settings."}}
    start = datetime.fromisoformat(f"{ap['appt_date']}T{ap['appt_time']}")
    warn = []
    if new_status == "No Show" and now_local() < start:
        return {"ok": False, "errors": {"status": "A no-show can only be recorded after the appointment time."}}
    if new_status == "Cancelled":
        if now_local() > start and role != "admin":
            return {"ok": False, "errors": {"status": "The appointment time has passed; record a no-show instead."}}
        if start - now_local() < timedelta(hours=4):
            warn.append("Cancelled less than 4 hours before the appointment: by policy only 50% of a prepaid fee is refundable.")
    if new_status == "Patient Arrived" and ap["appt_date"] != date.today().isoformat():
        warn.append(f"The appointment is on {ap['appt_date']}, not today.")
    preview = {"title": f"Confirm: {new_status}", "summary": f"{ap['appointment_id']} · {ap['patient_name']} with {ap['doctor_name']} on {ap['appt_date']} {ap['appt_time']}",
               "changes": [{"label": "Status", "old": ap["status"], "new": new_status}] + ([{"label": "Note", "old": "", "new": note[:200]}] if note else []),
               "warnings": warn}
    return actions.propose("appointment", "status", user, {"appointment_id": appointment_id, "status": new_status, "note": note[:200]}, preview,
                           before={"status": ap["status"]}, target_id=appointment_id, origin=origin, session_id=session_id)


def _exec_status(a: dict, user: dict) -> dict:
    p = a["payload"]
    with store.tx() as c:
        cur = c.execute("SELECT * FROM appointments WHERE appointment_id=?", (p["appointment_id"],)).fetchone()
        if not cur:
            raise ValueError("Appointment not found.")
        if cur["status"] != a["before"]["status"]:
            raise ValueError(f"The appointment is now {cur['status']} (changed after this request was prepared).")
        if user["role"] == "doctor" and cur["doctor_id"] != user.get("doctor_id"):
            raise ValueError("This appointment belongs to another doctor.")
        now = store.now_str()
        extra = {"Patient Arrived": ", arrived_at=?", "Completed": ", completed_at=?", "Confirmed": ", confirmed_at=?"}.get(p["status"], "")
        args = [p["status"], now, (f"{cur['notes'] or ''} {p['note']}".strip() if p.get("note") else cur["notes"])] + ([now] if extra else []) + [p["appointment_id"]]
        c.execute(f"UPDATE appointments SET status=?, updated_at=?, notes=? {extra} WHERE appointment_id=?", args)
        if p["status"] == "Patient Arrived":
            du = store.user_for_doctor(cur["doctor_id"], c)
            if du:
                store.notify([du], "arrival", f"Patient arrived: {cur['patient_name']}", f"{cur['appointment_id']} · {cur['appt_time']}",
                             f"#/consult/{cur['appointment_id']}", c=c)
        if p["status"] == "Cancelled":
            du = store.user_for_doctor(cur["doctor_id"], c)
            if du:
                store.notify([du], "appointment", f"Appointment cancelled: {cur['patient_name']}", f"{cur['appt_date']} {cur['appt_time']}", "", c=c)
    return {"operation": p["status"].lower(), "appointment_id": p["appointment_id"], "target_id": p["appointment_id"], "status": p["status"],
            "patient_name": cur["patient_name"]}


# ---------------------------------------------------------------- availability & leave proposals
def _own_or_admin(user: dict, doctor_id: str) -> bool:
    return auth.has(user, "availability.manage_all") or (user["role"] == "doctor" and user.get("doctor_id") == doctor_id)


def affected_appointments(doctor_id: str, date_from: str, date_to: str | None = None, *, days: list[str] | None = None,
                          windows: list[tuple[int, int]] | None = None) -> list[dict]:
    rows = store.rows(f"""SELECT appointment_id, patient_name, patient_id, appt_date, appt_time, status FROM appointments WHERE doctor_id=? AND appt_date >= ?
                          {'AND appt_date <= ?' if date_to else ''} AND status IN ({','.join('?' * len(OPEN))}) ORDER BY appt_date, appt_time""",
                      [doctor_id, date_from] + ([date_to] if date_to else []) + list(OPEN))
    if days is None and windows is None:
        return rows
    out = []
    for r in rows:
        wd = DAYS[date.fromisoformat(r["appt_date"]).weekday()]
        t = _min(r["appt_time"])
        if (days is not None and wd not in days) or (windows is not None and not any(a <= t < b for a, b in windows)):
            out.append(r)
    return out


def propose_availability(user: dict, doctor_id: str, fields: dict, origin: str = "ui") -> dict:
    if not _own_or_admin(user, doctor_id):
        return {"ok": False, "forbidden": True, "errors": {"_": "You can only change your own availability."}}
    cur = availability(doctor_id)
    err = {}
    days = fields.get("working_days", cur["working_days"])
    days = [d[:3].title() for d in (days if isinstance(days, list) else str(days).split(","))]
    days = [d for d in DAYS if d in days]
    if not days and fields.get("accepting", True):
        err["working_days"] = "Choose at least one working day (or switch off 'accepting appointments')."
    st, en = norm_time(fields.get("start_time", cur["start_time"])), norm_time(fields.get("end_time", cur["end_time"]))
    if not st or not en or st >= en:
        err["end_time"] = "Consultation end time must be after the start time (HH:MM)."
    bs, be = fields.get("break_start", cur["break_start"]) or "", fields.get("break_end", cur["break_end"]) or ""
    if bs or be:
        bs, be = norm_time(bs), norm_time(be)
        if not bs or not be or bs >= be:
            err["break_end"] = "Break end must be after break start."
        elif st and en and not (st <= bs and be <= en):
            err["break_start"] = "The break must fall within consultation hours."
    ev = (fields.get("evening", cur["evening"]) or "").replace(" ", "")
    if ev:
        m = re.match(r"^(\d{1,2}:\d{2})-(\d{1,2}:\d{2})$", ev)
        a_, b_ = (norm_time(m.group(1)), norm_time(m.group(2))) if m else (None, None)
        if not (a_ and b_ and a_ < b_) or (en and a_ < en):
            err["evening"] = "Evening session must look like 17:00-19:00 and start after the main session."
        else:
            ev = f"{a_}-{b_}"
    try:
        slot = int(fields.get("slot_minutes", cur["slot_minutes"]))
        assert slot in (10, 15, 20, 30, 45, 60)
    except (TypeError, ValueError, AssertionError):
        err["slot_minutes"] = "Slot length must be 10, 15, 20, 30, 45 or 60 minutes."
        slot = cur["slot_minutes"]
    accepting = bool(fields.get("accepting", cur["accepting"]))
    if err:
        return {"ok": False, "errors": err}
    new = {"working_days": days, "start_time": st, "end_time": en, "evening": ev, "break_start": bs or "", "break_end": be or "", "slot_minutes": slot,
           "accepting": accepting, "note": str(fields.get("note", cur["note"]) or "")[:120]}
    labels = {"working_days": "Working days", "start_time": "Start", "end_time": "End", "evening": "Evening session", "break_start": "Break start",
              "break_end": "Break end", "slot_minutes": "Slot (min)", "accepting": "Accepting appointments", "note": "Note"}
    fmt = lambda v: ", ".join(v) if isinstance(v, list) else ("Yes" if v is True else "No" if v is False else str(v))  # noqa: E731
    changes = [{"label": labels[k], "old": fmt(cur[k]), "new": fmt(v)} for k, v in new.items() if fmt(cur[k]) != fmt(v)]
    if not changes:
        return {"ok": False, "errors": {"_": "No changes."}}
    windows = [(_min(st), _min(en))] + ([(_min(ev[:5]), _min(ev[6:]))] if ev else [])
    if bs and be:
        windows = [w for s0, s1 in windows for w in ((s0, _min(bs)), (_min(be), s1)) if w[0] < w[1]]
    hit = affected_appointments(doctor_id, date.today().isoformat(), days=days, windows=windows) if accepting else \
        affected_appointments(doctor_id, date.today().isoformat())
    warn = [f"{len(hit)} booked appointment(s) fall outside the new availability. They will NOT be deleted: they are flagged for reassignment "
            "and the reception desk and Super Admin are notified."] if hit else []
    preview = {"title": "Confirm availability change", "summary": f"Availability of {cur['doctor_name']} ({doctor_id})", "changes": changes, "warnings": warn,
               "affected": hit[:20]}
    return actions.propose("availability", "update", user, {"doctor_id": doctor_id, **new, "affected": [h["appointment_id"] for h in hit]}, preview,
                           before={k: cur[k] for k in new}, target_id=doctor_id, origin=origin)


def _flag(c, ids: list[str], why: str, doctor_name: str) -> int:
    n = 0
    for aid in ids:
        n += c.execute("UPDATE appointments SET review_flag=1, review_reason=?, updated_at=? WHERE appointment_id=? AND status IN ('Pending Confirmation','Confirmed')",
                       (why, store.now_str(), aid)).rowcount
    if n:
        store.notify(store.users_with_role("admin", c) + store.users_with_role("receptionist", c), "review", f"{n} appointment(s) need reassignment",
                     f"{doctor_name}: {why}", "#/appointments?flag=1", c=c)
    return n


def _exec_availability(a: dict, user: dict) -> dict:
    p = a["payload"]
    cur = availability(p["doctor_id"])
    if any(str(cur[k]) != str(v) for k, v in a["before"].items()):
        raise ValueError("Availability was changed by someone else after this request was prepared.")
    with store.tx() as c:
        c.execute("""INSERT INTO doctor_availability VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(doctor_id) DO UPDATE SET working_days=excluded.working_days,
                     start_time=excluded.start_time, end_time=excluded.end_time, evening=excluded.evening, break_start=excluded.break_start,
                     break_end=excluded.break_end, slot_minutes=excluded.slot_minutes, accepting=excluded.accepting, note=excluded.note,
                     updated_at=excluded.updated_at, updated_by=excluded.updated_by""",
                  (p["doctor_id"], ", ".join(p["working_days"]), p["start_time"], p["end_time"], p["evening"], p["break_start"], p["break_end"],
                   p["slot_minutes"], 1 if p["accepting"] else 0, p["note"], store.now_str(), user["username"]))
        n = _flag(c, p.get("affected", []), "Outside the doctor's updated availability", cur["doctor_name"])
    return {"operation": "availability updated", "doctor_id": p["doctor_id"], "target_id": p["doctor_id"], "flagged_appointments": n}


def propose_leave(user: dict, doctor_id: str, date_from: str, date_to: str, reason: str = "", origin: str = "ui") -> dict:
    if not _own_or_admin(user, doctor_id):
        return {"ok": False, "forbidden": True, "errors": {"_": "You can only apply leave for yourself."}}
    d0, d1 = parse_date(date_from), parse_date(date_to or date_from)
    if not d0 or not d1 or d1 < d0:
        return {"ok": False, "errors": {"date_to": "Enter a valid date range (end on or after start)."}}
    if d0 < date.today():
        return {"ok": False, "errors": {"date_from": "Leave cannot start in the past."}}
    if (d1 - d0).days > 90:
        return {"ok": False, "errors": {"date_to": "A single leave entry can cover at most 90 days."}}
    if leaves(doctor_id, d0.isoformat(), d1.isoformat()):
        return {"ok": False, "errors": {"_": "Overlaps an existing leave entry."}}
    d = doctor(doctor_id)
    hit = affected_appointments(doctor_id, d0.isoformat(), d1.isoformat())
    preview = {"title": "Confirm leave", "summary": f"{d['doctor_name']} on leave {d0.isoformat()} to {d1.isoformat()}",
               "fields": _appt_rows({"Doctor": d["doctor_name"], "From": d0.isoformat(), "To": d1.isoformat(), "Reason": reason[:120]}),
               "warnings": [f"{len(hit)} booked appointment(s) in this period will be flagged for reassignment (not deleted); reception and the Super Admin are notified."] if hit else [],
               "affected": hit[:20]}
    return actions.propose("availability", "leave", user, {"doctor_id": doctor_id, "date_from": d0.isoformat(), "date_to": d1.isoformat(), "reason": reason[:120]},
                           preview, target_id=doctor_id, origin=origin)


def _exec_leave(a: dict, user: dict) -> dict:
    p = a["payload"]
    if leaves(p["doctor_id"], p["date_from"], p["date_to"]):
        raise ValueError("Overlaps a leave entry created after this request was prepared.")
    d = doctor(p["doctor_id"])
    with store.tx() as c:
        lid = store.next_id(c, "doctor_leaves", "leave_id", "LV", 5)
        c.execute("INSERT INTO doctor_leaves VALUES (?,?,?,?,?,?,?,?)", (lid, p["doctor_id"], p["date_from"], p["date_to"], p["reason"], "active",
                                                                         store.now_str(), user["username"]))
        ids = [r[0] for r in c.execute(f"""SELECT appointment_id FROM appointments WHERE doctor_id=? AND appt_date BETWEEN ? AND ? AND status IN
                                           ({','.join('?' * len(OPEN))})""", [p["doctor_id"], p["date_from"], p["date_to"], *OPEN])]
        n = _flag(c, ids, f"Doctor on leave {p['date_from']} to {p['date_to']}", d["doctor_name"])
    return {"operation": "leave added", "leave_id": lid, "doctor_id": p["doctor_id"], "target_id": p["doctor_id"], "flagged_appointments": n}


def propose_cancel_leave(user: dict, leave_id: str, origin: str = "ui") -> dict:
    lv = store.row("SELECT * FROM doctor_leaves WHERE leave_id=?", (leave_id,))
    if not lv or lv["status"] != "active":
        return {"ok": False, "errors": {"_": "Leave entry not found."}}
    if not _own_or_admin(user, lv["doctor_id"]):
        return {"ok": False, "forbidden": True, "errors": {"_": "Not your leave entry."}}
    preview = {"title": "Confirm leave cancellation", "summary": f"Cancel leave {lv['date_from']} to {lv['date_to']}", "fields": []}
    return actions.propose("availability", "cancel_leave", user, {"leave_id": leave_id}, preview, target_id=lv["doctor_id"], origin=origin)


def _exec_cancel_leave(a: dict, user: dict) -> dict:
    n = store.execute("UPDATE doctor_leaves SET status='cancelled' WHERE leave_id=? AND status='active'", (a["payload"]["leave_id"],))
    if not n:
        raise ValueError("Leave entry no longer active.")
    return {"operation": "leave cancelled", "leave_id": a["payload"]["leave_id"], "target_id": a["target_id"]}


actions.register("appointment", "book", ("appointments.book",), _exec_book, "Appointment booking")
actions.register("appointment", "reschedule", ("appointments.book", "appointments.manage_all"), _exec_reschedule, "Appointment reschedule")
actions.register("appointment", "status", ("appointments.arrival", "appointments.update_own", "appointments.manage_all", "appointments.cancel"),
                 _exec_status, "Appointment status update")
actions.register("availability", "update", ("availability.manage_own", "availability.manage_all"), _exec_availability, "Availability update")
actions.register("availability", "leave", ("availability.manage_own", "availability.manage_all"), _exec_leave, "Leave")
actions.register("availability", "cancel_leave", ("availability.manage_own", "availability.manage_all"), _exec_cancel_leave, "Leave cancellation")


# ---------------------------------------------------------------- queries
def list_appointments(user: dict, *, date_from: str = "", date_to: str = "", status: str = "", doctor_id: str = "", patient_id: str = "",
                      department: str = "", flag: str = "", search: str = "", page: int = 1, page_size: int = 50) -> dict:
    w, a = [], []
    if user["role"] == "doctor":
        w.append("doctor_id=?")
        a.append(user.get("doctor_id") or "-")
    elif doctor_id:
        w.append("doctor_id=?")
        a.append(doctor_id)
    for val, col, op in ((date_from, "appt_date", ">="), (date_to, "appt_date", "<="), (department, "department", "=")):
        if val:
            w.append(f"{col} {op} ?")
            a.append(val)
    if status:
        sts = status.split(",")
        w.append(f"status IN ({','.join('?' * len(sts))})")
        a += sts
    if patient_id:
        w.append("patient_id=?")
        a.append(norm_pid(patient_id) or patient_id)
    if flag == "1":
        w.append("review_flag=1 AND status IN ('Pending Confirmation','Confirmed')")
    if search:
        w.append("(patient_name LIKE ? OR patient_id LIKE ? OR appointment_id LIKE ? OR doctor_name LIKE ?)")
        a += [f"%{search}%"] * 4
    W = ("WHERE " + " AND ".join(w)) if w else ""
    page, size = max(1, page), max(1, min(200, page_size))
    total = store.scalar(f"SELECT COUNT(*) FROM appointments {W}", a)
    rows = store.rows(f"SELECT * FROM appointments {W} ORDER BY appt_date DESC, appt_time ASC LIMIT ? OFFSET ?", a + [size, (page - 1) * size])
    counts = {r["status"]: r["n"] for r in store.rows(f"SELECT status, COUNT(*) n FROM appointments {W} GROUP BY status", a)}
    return {"total": total, "page": page, "page_size": size, "rows": rows, "counts": counts}


def appointment_stats(user: dict) -> dict:
    today = date.today().isoformat()
    w, a = ("WHERE doctor_id=?", [user.get("doctor_id") or "-"]) if user["role"] == "doctor" else ("", [])
    pre = f"{w} {'AND' if w else 'WHERE'}"
    s = lambda sql, args=(): store.scalar(f"SELECT COUNT(*) FROM appointments {pre} {sql}", a + list(args)) or 0  # noqa: E731
    return {"today": s("appt_date=? AND status NOT IN ('Rescheduled')", [today]),
            "today_waiting": s("appt_date=? AND status IN ('Patient Arrived','In Consultation')", [today]),
            "upcoming": s("appt_date>=? AND status IN ('Pending Confirmation','Confirmed')", [today]),
            "pending_confirmation": s("status='Pending Confirmation' AND appt_date>=?", [today]),
            "completed": s("status='Completed'"), "cancelled": s("status='Cancelled'"), "no_show": s("status='No Show'"),
            "arrived_today": s("appt_date=? AND status IN ('Patient Arrived','In Consultation','Completed')", [today]),
            "needs_review": s("review_flag=1 AND status IN ('Pending Confirmation','Confirmed')"),
            "pending_consultations": s("status IN ('Patient Arrived','In Consultation')"),
            "total": store.scalar(f"SELECT COUNT(*) FROM appointments {w}", a) or 0}


def availability_board(day: date, department: str = "") -> list[dict]:
    """Per active OPD doctor: working that day?, free/booked slots, next free slot."""
    docs = q("SELECT * FROM doctors WHERE doctor_status='Active'" + (" AND department=?" if department else "") + " ORDER BY department, doctor_name",
             (department,) if department else ())
    out = []
    for d in docs:
        if d["department"] in NOT_BOOKABLE_DEPTS:
            continue
        ds = day_slots(d["doctor_id"], day)
        free = [s["time"] for s in ds["slots"] if s["available"]]
        out.append({**_dsum(d), "working": ds["working"], "note": "" if ds["working"] else ds["reason"], "free": len(free), "booked": ds.get("booked", 0),
                    "next_free": free[0] if free else None,
                    "next_day": None if free else (next_available(d["doctor_id"], day + timedelta(days=1), 10, 1) or [None])[0]})
    return out
