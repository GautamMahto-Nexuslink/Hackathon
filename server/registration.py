"""Patient registration, identification / verification and demographic updates.

New patients are written to patient_index.csv (atomic tmp + os.replace) and hospital.db in one step, so every existing
screen, analytics query and chatbot tool sees them. Patient-reported medical information collected at the desk
(known conditions, allergies, medicines, surgeries) is kept separately in app_state.db (patient_intake) and is always
labelled "patient-reported, not clinically verified" - it never enters the verified clinical tables.

Transaction policy for "register + book": all-or-nothing. The patient row, the CSV, the intake record and the
appointment are prepared in open transactions and committed together; if the appointment cannot be created (for
example the slot was just taken) nothing is saved and the user is told why. To register without an appointment,
leave the appointment out.
"""
from __future__ import annotations

import csv
import json
import os
import re
from datetime import date
from typing import Any

from . import actions, auth, scheduling, store
from .hospital import KDIR, WRITE_LOCK, norm_pid, policies, q, q1, write_connection

PATIENTS_CSV = KDIR / "patient_index.csv"
GENDERS = ["Male", "Female", "Other"]
BLOOD_GROUPS = ["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"]
MARITAL = ["Single", "Married", "Widowed", "Divorced", "Not applicable (minor)"]
LANGUAGES = ["English", "Hindi", "Marathi", "Gujarati", "Tamil", "Telugu", "Kannada", "Bengali", "Malayalam", "Punjabi", "Urdu"]
REQUIRED = ["first_name", "last_name", "date_of_birth", "gender", "phone_number", "city", "state"]
LABELS = {"first_name": "First name", "last_name": "Last name", "date_of_birth": "Date of birth", "gender": "Gender", "blood_group": "Blood group",
          "phone_number": "Mobile number", "email": "Email", "address_line": "Address", "city": "City", "state": "State", "postal_code": "PIN code",
          "marital_status": "Marital status", "occupation": "Occupation", "emergency_contact": "Emergency contact", "preferred_language": "Preferred language",
          "insurance_provider": "Insurance provider", "insurance_policy_id": "Insurance policy ID", "known_conditions": "Existing conditions (reported)",
          "allergies": "Allergies (reported)", "current_medications": "Current medicines (reported)", "previous_surgeries": "Previous surgeries (reported)",
          "medical_history_notes": "Other history (reported)", "primary_doctor_id": "Primary doctor", "patient_status": "Patient status"}
DEMOGRAPHIC = ["first_name", "last_name", "date_of_birth", "gender", "blood_group", "phone_number", "email", "city", "state", "postal_code", "marital_status",
               "occupation", "emergency_contact", "preferred_language", "insurance_provider", "insurance_policy_id"]
CONTACT_ONLY = ["phone_number", "email", "city", "state", "postal_code", "emergency_contact", "preferred_language"]
REPORTED = ["known_conditions", "allergies", "current_medications", "previous_surgeries", "medical_history_notes"]
INTAKE = ["address_line"] + REPORTED


def states() -> list[str]:
    return [r["state"] for r in q("SELECT DISTINCT state FROM patient_index WHERE state != '' ORDER BY 1")]


def options() -> dict:
    return {"genders": GENDERS, "blood_groups": BLOOD_GROUPS, "marital": MARITAL, "languages": LANGUAGES, "states": states(), "required": REQUIRED,
            "labels": LABELS, "departments": sorted(d for d in policies()["general_information"]["departments"] if d not in scheduling.NOT_BOOKABLE_DEPTS),
            "insurers": policies()["insurance_and_billing"]["empanelled_insurers"],
            "registration_fee": policies()["patient_registration"]["registration_fee"]["display"]}


# ---------------------------------------------------------------- normalisation
def norm_phone(v: Any) -> str | None:
    d = re.sub(r"\D", "", str(v or ""))
    if len(d) == 12 and d.startswith("91"):
        d = d[2:]
    elif len(d) == 11 and d.startswith("0"):
        d = d[1:]
    if len(d) != 10 or d[0] not in "6789":
        return None
    return f"+91 {d[:5]} {d[5:]}"


def phone_digits(v: str) -> str:
    return re.sub(r"\D", "", v or "")[-10:]


def _choice(v: Any, opts: list[str]) -> str | None:
    s = str(v or "").strip().lower()
    for o in opts:
        if s == o.lower():
            return o
    aliases = {"m": "Male", "male": "Male", "man": "Male", "purush": "Male", "f": "Female", "female": "Female", "woman": "Female", "mahila": "Female",
               "unmarried": "Single", "shaadi shuda": "Married", "vivahit": "Married"}
    if s in aliases and aliases[s] in opts:
        return aliases[s]
    for o in opts:
        if s and o.lower().startswith(s):
            return o
    return None


def _name(v: Any) -> str | None:
    s = re.sub(r"\s+", " ", str(v or "")).strip()
    if not re.match(r"^[A-Za-z][A-Za-z .'-]{0,39}$", s):
        return None
    return " ".join(w[:1].upper() + w[1:] for w in s.split())


def age_on(dob: date, ref: date | None = None) -> int:
    ref = ref or date.today()
    return ref.year - dob.year - ((ref.month, ref.day) < (dob.month, dob.day))


def normalise(fields: dict, allowed: list[str] | None = None) -> tuple[dict, dict]:
    out, err = {}, {}
    allowed = allowed or (DEMOGRAPHIC + INTAKE + ["full_name"])
    f = dict(fields or {})
    if f.get("full_name") and not (f.get("first_name") or f.get("last_name")) and "full_name" in allowed:
        parts = re.sub(r"\s+", " ", str(f["full_name"]).strip()).split(" ")
        if len(parts) >= 2:
            f["first_name"], f["last_name"] = " ".join(parts[:-1]), parts[-1]
        else:
            err["last_name"] = "Please give both first and last name."
    for k, v in f.items():
        if k not in allowed or k == "full_name" or v is None:
            continue
        v = v.strip() if isinstance(v, str) else v
        if k in ("first_name", "last_name"):
            n = _name(v)
            if not n:
                err[k] = f"{LABELS[k]}: letters only (max 40)."
            else:
                out[k] = n
        elif k == "date_of_birth":
            d = scheduling.parse_date(v)
            if not d:
                err[k] = "Date of birth: use a date like 15-08-1998."
            elif d > date.today():
                err[k] = "Date of birth cannot be in the future."
            elif age_on(d) > 115:
                err[k] = "Date of birth gives an age above 115 years; please check it."
            else:
                out[k] = d.isoformat()
        elif k == "gender":
            g = _choice(v, GENDERS)
            if not g:
                err[k] = "Gender must be Male, Female or Other."
            else:
                out[k] = g
        elif k == "blood_group":
            s = str(v).upper().replace(" ", "").replace("POSITIVE", "+").replace("NEGATIVE", "-").replace("VE", "")
            if s in ("", "UNKNOWN", "NOTKNOWN", "NA", "DONTKNOW", "NOTPROVIDED"):
                out[k] = ""
            elif s not in BLOOD_GROUPS:
                err[k] = f"Blood group must be one of {', '.join(BLOOD_GROUPS)} (or leave it empty)."
            else:
                out[k] = s
        elif k == "phone_number":
            p = norm_phone(v)
            if not p:
                err[k] = "Mobile number must be a valid 10-digit Indian mobile number (starting 6-9)."
            else:
                out[k] = p
        elif k == "email":
            if v and not auth.valid_email(str(v)):
                err[k] = "Email address is not valid."
            else:
                out[k] = str(v).lower()
        elif k == "postal_code":
            if v and not re.match(r"^[1-9]\d{5}$", str(v)):
                err[k] = "PIN code must be 6 digits."
            else:
                out[k] = str(v)
        elif k == "state":
            st = _choice(v, states()) or (str(v).title() if re.match(r"^[A-Za-z ]{3,40}$", str(v)) else None)
            if not st:
                err[k] = "State is not valid."
            else:
                out[k] = st
        elif k == "city":
            if not re.match(r"^[A-Za-z][A-Za-z .'-]{1,40}$", str(v)):
                err[k] = "City: letters only."
            else:
                out[k] = str(v).title()
        elif k == "marital_status":
            m = _choice(v, MARITAL)
            if v and not m:
                err[k] = f"Marital status must be one of: {', '.join(MARITAL)}."
            else:
                out[k] = m or ""
        elif k == "preferred_language":
            lg = _choice(v, LANGUAGES)
            if v and not lg:
                err[k] = f"Language must be one of: {', '.join(LANGUAGES)}."
            else:
                out[k] = lg or ""
        elif k == "insurance_provider":
            ins = _choice(v, policies()["insurance_and_billing"]["empanelled_insurers"]) if v else ""
            if v and not ins:
                out[k] = str(v)[:80]
            else:
                out[k] = ins or ""
        else:
            out[k] = str(v)[:300 if k in REPORTED or k == "address_line" else 120]
    return out, err


# ---------------------------------------------------------------- duplicates & identification
def mask_phone(p: str) -> str:
    d = phone_digits(p)
    return f"+91 •••••• {d[-4:]}" if d else ""


def _masked(r: dict) -> dict:
    return {"patient_id": r["user_id"], "name": f"{r['first_name']} {r['last_name']}", "gender": r["gender"], "age": r["age"], "city": r["city"],
            "phone": mask_phone(r["phone_number"]), "status": r["patient_status"], "registered": r["registration_date"]}


def duplicates(rec: dict) -> dict:
    """exact: same name and date of birth (blocks registration). possible: same mobile or email (warn - families share phones)."""
    exact, possible = [], []
    if rec.get("first_name") and rec.get("last_name") and rec.get("date_of_birth"):
        exact = [_masked(r) for r in q("""SELECT * FROM patient_index WHERE lower(first_name)=lower(?) AND lower(last_name)=lower(?) AND date_of_birth=?""",
                                       (rec["first_name"], rec["last_name"], rec["date_of_birth"]))]
    seen = {e["patient_id"] for e in exact}
    if rec.get("phone_number"):
        d = phone_digits(rec["phone_number"])
        for r in q("SELECT * FROM patient_index WHERE replace(phone_number,' ','') LIKE ?", (f"%{d}",)):
            if r["user_id"] not in seen:
                seen.add(r["user_id"])
                possible.append({**_masked(r), "match": "same mobile number"})
    if rec.get("email"):
        for r in q("SELECT * FROM patient_index WHERE lower(email)=lower(?)", (rec["email"],)):
            if r["user_id"] not in seen:
                seen.add(r["user_id"])
                possible.append({**_masked(r), "match": "same email"})
    return {"exact": exact, "possible": possible[:10]}


def identify(*, patient_id: str = "", mobile: str = "", name: str = "", date_of_birth: str = "", user: dict | None = None) -> dict:
    """Unverified search: returns masked identity only (no medical data)."""
    rows: list[dict] = []
    how = ""
    if patient_id:
        pid = norm_pid(patient_id)
        rows = q("SELECT * FROM patient_index WHERE user_id=?", (pid,)) if pid else []
        how = "patient ID"
    elif mobile:
        d = phone_digits(mobile)
        if len(d) < 10:
            return {"ok": False, "error": "Enter the full 10-digit mobile number."}
        rows = q("SELECT * FROM patient_index WHERE replace(phone_number,' ','') LIKE ? ORDER BY user_id LIMIT 20", (f"%{d}",))
        how = "mobile number"
    elif name:
        parts = re.sub(r"\s+", " ", name.strip()).split(" ")
        dob = scheduling.parse_date(date_of_birth) if date_of_birth else None
        if len(parts) < 2:
            return {"ok": False, "error": "Give the first and last name (and the date of birth) to search by name."}
        sql = "SELECT * FROM patient_index WHERE lower(first_name)=lower(?) AND lower(last_name)=lower(?)"
        args: list = [" ".join(parts[:-1]), parts[-1]]
        if dob:
            sql += " AND date_of_birth=?"
            args.append(dob.isoformat())
        rows = q(sql + " ORDER BY user_id LIMIT 20", tuple(args))
        how = "name" + (" and date of birth" if dob else "")
    else:
        return {"ok": False, "error": "Search by patient ID, registered mobile number, or name and date of birth."}
    store.audit("patient.identify", "searched", {"by": how, "results": len(rows)}, user=user, domain="patient")
    res = [_masked(r) for r in rows]
    msg = ("No registered patient matches. If the patient has never visited, register them as a new patient." if not res else
           "One possible match. Verify identity (date of birth or registered mobile) before using the record." if len(res) == 1 else
           f"{len(res)} patients match. Do not pick one automatically - ask for the patient ID or date of birth to verify.")
    return {"ok": True, "searched_by": how, "matches": res, "message": msg}


def verify(patient_id: str, *, date_of_birth: str = "", mobile: str = "", user: dict | None = None) -> dict:
    """Second-factor check; on success returns the booking context (identity, previous conditions and doctors, appointments)."""
    pid = norm_pid(patient_id)
    p = scheduling.patient_brief(pid) if pid else None
    if not p:
        return {"ok": False, "verified": False, "error": "Patient not found."}
    ok = False
    if date_of_birth:
        d = scheduling.parse_date(date_of_birth)
        ok = bool(d) and d.isoformat() == p["date_of_birth"]
    elif mobile:
        ok = phone_digits(mobile) == phone_digits(p["phone_number"]) and len(phone_digits(mobile)) == 10
    store.audit("patient.verify", "verified" if ok else "mismatch", {"factor": "date_of_birth" if date_of_birth else "mobile"}, user=user, domain="patient",
                target_id=pid or "")
    if not ok:
        return {"ok": True, "verified": False, "message": "The details do not match the registered record. Ask again or use another identifier."}
    return {"ok": True, "verified": True, **booking_context(pid)}


def booking_context(pid: str) -> dict:
    p = scheduling.patient_brief(pid)
    conds = scheduling.previous_conditions(pid)
    appts = store.rows("SELECT appointment_id, appt_date, appt_time, doctor_name, department, status, reason FROM appointments WHERE patient_id=? ORDER BY appt_date DESC LIMIT 10", (pid,))
    last = q("SELECT visit_date, department, doctor_id FROM medical_history WHERE user_id=? ORDER BY visit_date DESC LIMIT 1", (pid,))
    prim = scheduling.doctor(p["primary_doctor_id"]) if p.get("primary_doctor_id") else None
    return {"patient": {"patient_id": pid, "name": f"{p['first_name']} {p['last_name']}", "gender": p["gender"], "age": p["age"],
                        "date_of_birth": p["date_of_birth"], "phone": p["phone_number"], "city": p["city"], "status": p["patient_status"],
                        "registered": p["registration_date"], "primary_doctor": prim["doctor_name"] if prim else None},
            "previous_conditions": [{k: c[k] for k in ("code", "diagnosis", "department", "last_visit", "visits", "doctor_id", "doctor_name", "doctor_status")}
                                    for c in conds[:15]],
            "last_visit": last[0] if last else None, "appointments": appts,
            "note": "Shown for scheduling only: condition names and treating doctors, not the full medical record."}


# ---------------------------------------------------------------- register (patient + optional appointment)
def _preview_rows(rec: dict) -> list[dict]:
    return [{"field": k, "label": LABELS.get(k, k), "value": v} for k, v in rec.items() if v not in (None, "") and k in LABELS]


def validate_registration(fields: dict) -> dict:
    clean, err = normalise(fields)
    missing = [f for f in REQUIRED if not clean.get(f) and f not in err]
    dup = duplicates(clean)
    return {"clean": clean, "errors": err, "missing": [{"field": f, "label": LABELS[f]} for f in missing], "duplicates": dup,
            "complete": not missing and not err and not dup["exact"]}


def propose_register(user: dict, fields: dict, appointment: dict | None = None, *, source: str = "reception-desk", origin: str = "ui",
                     session_id: str = "") -> dict:
    v = validate_registration(fields)
    clean = v["clean"]
    if v["duplicates"]["exact"]:
        return {"ok": False, "duplicate": True, "duplicates": v["duplicates"],
                "errors": {"_": "This person appears to be registered already (same name and date of birth). Use the existing record instead of creating a duplicate."}}
    if v["missing"] or v["errors"]:
        return {"ok": False, "missing_fields": v["missing"], "errors": v["errors"], "collected": _preview_rows(clean)}
    age = age_on(date.fromisoformat(clean["date_of_birth"]))
    appt = None
    warnings = [f"Possible existing record: {d['name']} ({d['patient_id']}, {d['match']})." for d in v["duplicates"]["possible"]]
    if appointment and appointment.get("doctor_id"):
        reason = (appointment.get("reason") or "").strip()
        if not reason:
            return {"ok": False, "errors": {"reason": "The reason for the visit is required to book the appointment."}}
        tri = scheduling.triage(reason)
        if tri:
            return {"ok": False, "emergency": tri, "errors": {"reason": tri["message"]}}
        bc, berr = scheduling.validate_booking("", appointment["doctor_id"], appointment.get("appt_date", ""), appointment.get("appt_time", ""), new_patient=True)
        if berr:
            return {"ok": False, "errors": {f"appointment_{k}": val for k, val in berr.items()}}
        d = bc["doctor"]
        if age >= 1 and d["specialization"] == "Neonatologist":
            warnings.append("The selected doctor is a neonatologist.")
        appt = {"doctor_id": d["doctor_id"], "doctor_name": d["doctor_name"], "department": d["department"], "appt_date": bc["appt_date"],
                "appt_time": bc["appt_time"], "duration_min": bc["duration_min"], "appointment_type": "New consultation", "reason": reason[:300],
                "booking_source": source if source in scheduling.SOURCES else "reception-desk", "status": "Confirmed",
                "allocation_reason": (appointment.get("allocation_reason") or "")[:600], "consultation_fee": d["consultation_fee"]}
    patient = {k: clean.get(k, "") for k in DEMOGRAPHIC}
    patient["age"] = str(age)
    if age < 18 and not patient.get("marital_status"):
        patient["marital_status"] = "Not applicable (minor)"
    intake = {k: clean.get(k, "") for k in INTAKE}
    next_pid = f"PAT{(q1('SELECT MAX(CAST(substr(user_id,4) AS INTEGER)) FROM patient_index') or 0) + 1:06d}"
    rows = _preview_rows({**{k: v for k, v in patient.items() if k != "age"}, "address_line": intake["address_line"]})
    rows.insert(3, {"field": "age", "label": "Age", "value": f"{age} years"})
    reported = [{"field": k, "label": LABELS[k], "value": intake[k]} for k in REPORTED if intake.get(k)]
    preview = {"title": "Confirm patient registration" + (" and appointment" if appt else ""),
               "summary": f"Register {patient['first_name']} {patient['last_name']} ({patient['gender']}, {age} y)" + (
                   f" and book {appt['doctor_name']} on {appt['appt_date']} at {appt['appt_time']}" if appt else ""),
               "fields": rows, "reported": reported,
               "appointment": [{"label": "Reason for visit", "value": appt["reason"]}, {"label": "Department", "value": appt["department"]},
                               {"label": "Doctor", "value": appt["doctor_name"]}, {"label": "Date", "value": appt["appt_date"]},
                               {"label": "Time", "value": f"{appt['appt_time']} ({appt['duration_min']} min)"},
                               {"label": "Consultation fee", "value": f"₹{appt['consultation_fee']}"},
                               {"label": "Why this doctor", "value": appt["allocation_reason"]}] if appt else [],
               "warnings": warnings + ([] if appt else ["No appointment will be booked."]),
               "note": f"The patient ID is generated only when you confirm (next available: {next_pid}). Registration fee "
                       f"{policies()['patient_registration']['registration_fee']['display']}. Patient-reported medical details are stored as unverified."}
    return actions.propose("patient", "register", user, {"patient": patient, "intake": intake, "appointment": appt, "source": source}, preview,
                           origin=origin, session_id=session_id)


def _csv_header() -> list[str]:
    with open(PATIENTS_CSV, encoding="utf-8") as fh:
        return next(csv.reader(fh))


def _write_csv(transform) -> str:
    """Rewrite patient_index.csv into a tmp file through transform(rows)->rows; caller os.replace()s it."""
    tmp = PATIENTS_CSV.with_suffix(".csv.tmp")
    with open(PATIENTS_CSV, encoding="utf-8", newline="") as fh:
        rows = list(csv.reader(fh))
    rows = transform(rows)
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        csv.writer(fh, lineterminator="\n").writerows(rows)
    return str(tmp)


def _exec_register(a: dict, user: dict) -> dict:
    p, intake, appt = dict(a["payload"]["patient"]), a["payload"]["intake"], a["payload"]["appointment"]
    if duplicates(p)["exact"]:
        raise ValueError("A patient with the same name and date of birth was registered after this request was prepared.")
    if appt:
        why = scheduling.slot_check(appt["doctor_id"], date.fromisoformat(appt["appt_date"]), appt["appt_time"])
        if why:
            raise ValueError(f"The appointment slot is no longer available ({why}). Nothing was saved - choose another slot.")
    header = _csv_header()
    with WRITE_LOCK:
        con = write_connection()
        tmp = None
        try:
            con.execute("BEGIN IMMEDIATE")
            n = con.execute("SELECT MAX(CAST(substr(user_id,4) AS INTEGER)) FROM patient_index").fetchone()[0] or 0
            pid = f"PAT{n + 1:06d}"
            today = date.today().isoformat()
            rec = {**{h: "" for h in header}, **p, "user_id": pid, "registration_date": today, "patient_status": "Active",
                   "primary_doctor_id": appt["doctor_id"] if appt else ""}
            cols = [r[1] for r in con.execute("PRAGMA table_info(patient_index)")]
            con.execute(f"INSERT INTO patient_index ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", [rec.get(c, "") for c in cols])
            tmp = _write_csv(lambda rows: rows + [[rec.get(h, "") for h in header]])
            with store.tx() as c:
                c.execute("INSERT INTO patient_intake VALUES (?,?,?,?,?,?)", (pid, intake.get("address_line", ""),
                                                                            json.dumps({k: intake.get(k, "") for k in REPORTED}, ensure_ascii=False),
                                                                            user["username"], store.now_str(), a["payload"].get("source", "")))
                aid = None
                if appt:
                    aid = scheduling.insert_appointment(c, {**appt, "patient_id": pid, "patient_name": f"{p['first_name']} {p['last_name']}"}, user)
                con.commit()                       # patient row (hospital.db)
                os.replace(tmp, PATIENTS_CSV)      # CSV swap; the app_state transaction commits when this block exits
                tmp = None
        except Exception:
            con.rollback()
            if tmp and os.path.exists(tmp):
                os.remove(tmp)
            raise
        finally:
            con.close()
    return {"operation": "registered", "patient_id": pid, "target_id": pid, "patient_name": f"{p['first_name']} {p['last_name']}",
            "appointment_id": aid, "appointment": {k: appt[k] for k in ("doctor_name", "department", "appt_date", "appt_time")} if appt else None}


# ---------------------------------------------------------------- update demographics / status
def propose_update(user: dict, patient_id: str, changes: dict, origin: str = "ui") -> dict:
    pid = norm_pid(patient_id)
    cur = q("SELECT * FROM patient_index WHERE user_id=?", (pid,)) if pid else []
    if not cur:
        return {"ok": False, "errors": {"_": "Patient not found."}}
    cur = cur[0]
    if auth.has(user, "patients.update_demographics"):
        allowed = DEMOGRAPHIC + ["primary_doctor_id"]
    elif auth.has(user, "patients.update_contact"):
        allowed = CONTACT_ONLY
    else:
        return {"ok": False, "forbidden": True, "errors": {"_": "You cannot update patient details."}}
    want = {k: v for k, v in (changes or {}).items() if k != "patient_status"}
    blocked = [k for k in want if k not in allowed]
    if blocked:
        return {"ok": False, "forbidden": True, "errors": {k: "You are not allowed to change this field." for k in blocked}}
    clean, err = normalise({k: v for k, v in want.items() if k != "primary_doctor_id"}, allowed)
    if "primary_doctor_id" in want and want["primary_doctor_id"]:
        d = scheduling.doctor(want["primary_doctor_id"])
        if not d or d["doctor_status"] != "Active":
            err["primary_doctor_id"] = "Primary doctor must be an active doctor."
        else:
            clean["primary_doctor_id"] = d["doctor_id"]
    if "patient_status" in (changes or {}):
        if not auth.has(user, "patients.manage_status"):
            return {"ok": False, "forbidden": True, "errors": {"patient_status": "Only the Super Admin can change patient status."}}
        st = changes["patient_status"]
        if st not in ("Active", "Inactive"):
            err["patient_status"] = "Status can be set to Active or Inactive (deceased status comes only from a mortality record)."
        elif cur["patient_status"] == "Deceased":
            err["patient_status"] = "The record is marked deceased (mortality record exists); status cannot be changed here."
        else:
            clean["patient_status"] = st
    if err:
        return {"ok": False, "errors": err}
    if "date_of_birth" in clean:
        clean["age"] = str(age_on(date.fromisoformat(clean["date_of_birth"])))
    diff = [{"field": k, "label": LABELS.get(k, k.title()), "old": cur.get(k, ""), "new": v} for k, v in clean.items() if str(cur.get(k, "")) != str(v)]
    if not diff:
        return {"ok": False, "errors": {"_": "No changes: the new values equal the current ones."}}
    if any(d["field"] in ("first_name", "last_name", "date_of_birth") for d in diff):
        probe = {**cur, **clean}
        dup = [d for d in duplicates(probe)["exact"] if d["patient_id"] != pid]
        if dup:
            return {"ok": False, "errors": {"_": f"Another patient already has this name and date of birth ({dup[0]['patient_id']})."}}
    preview = {"title": "Confirm patient update", "summary": f"Update {cur['first_name']} {cur['last_name']} ({pid})", "changes": diff}
    return actions.propose("patient", "update", user, {"patient_id": pid, "changes": {d["field"]: d["new"] for d in diff}}, preview, before=cur,
                           target_id=pid, origin=origin)


def _exec_update(a: dict, user: dict) -> dict:
    pid, ch, before = a["payload"]["patient_id"], a["payload"]["changes"], a["before"]
    header = _csv_header()
    with WRITE_LOCK:
        con = write_connection()
        tmp = None
        try:
            con.execute("BEGIN IMMEDIATE")
            row = con.execute("SELECT * FROM patient_index WHERE user_id=?", (pid,)).fetchone()
            if not row or dict(row) != before:
                raise ValueError("The patient record changed after this request was prepared. Please review it again.")
            con.execute(f"UPDATE patient_index SET {', '.join(k + '=?' for k in ch)} WHERE user_id=?", list(ch.values()) + [pid])
            new = dict(con.execute("SELECT * FROM patient_index WHERE user_id=?", (pid,)).fetchone())
            idx = header.index("user_id")

            def repl(rows):
                hit = 0
                for i, r in enumerate(rows):
                    if i and r and r[idx] == pid:
                        rows[i] = [new.get(h, "") for h in header]
                        hit += 1
                if hit != 1:
                    raise ValueError("patient_index.csv is out of sync with the database for this patient.")
                return rows
            tmp = _write_csv(repl)
            con.commit()
            os.replace(tmp, PATIENTS_CSV)
            tmp = None
        except Exception:
            con.rollback()
            if tmp and os.path.exists(tmp):
                os.remove(tmp)
            raise
        finally:
            con.close()
    if "first_name" in ch or "last_name" in ch:
        store.execute("UPDATE appointments SET patient_name=? WHERE patient_id=?", (f"{new['first_name']} {new['last_name']}", pid))
    return {"operation": "updated", "patient_id": pid, "target_id": pid, "changes": list(ch)}


actions.register("patient", "register", ("patients.create",), _exec_register, "Patient registration")
actions.register("patient", "update", ("patients.update_demographics", "patients.update_contact", "patients.manage_status"), _exec_update, "Patient update")
