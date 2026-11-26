"""Consultation workspace: notes, diagnoses, prescriptions, lab requests, referrals and follow-ups by the treating doctor.

Entries are validated against the dataset's own catalogues (ICD-10 codes in diagnoses.csv, medicines and lab tests that
appear in the records), checked against the patient's recorded allergies, tied to one appointment, patient and doctor,
and saved only after the doctor confirms the preview. They are stored in app_state.db (consultations) and shown in the
patient's record as portal entries; the historical dataset files are not modified.
"""
from __future__ import annotations

import json
import re
from datetime import date

from . import actions, cache, scheduling, store
from .hospital import policies, q

FREQUENCIES = ["Once daily", "Twice daily", "Three times daily", "Four times daily", "At bedtime", "Every 8 hours", "Every 12 hours", "Once weekly",
               "As needed (SOS)"]
ROUTES = ["Oral", "Topical", "Inhalation", "Subcutaneous", "Intramuscular", "Intravenous", "Eye drops", "Ear drops", "Nasal", "Sublingual", "Rectal"]
URGENCY = ["Routine", "Urgent", "STAT"]


def catalogues() -> dict:
    def run():
        return {"diagnoses": q('SELECT "ICD-10_code" code, disease_name name, category, primary_department department FROM diagnoses ORDER BY disease_name'),
                "medications": q("""SELECT medication_name name, MAX(generic_name) generic, MAX(strength) strength, MAX(route) route, COUNT(*) n FROM medications
                                    GROUP BY medication_name ORDER BY medication_name"""),
                "lab_tests": q("SELECT test_name name, MAX(test_code) code FROM lab_reports GROUP BY test_name ORDER BY test_name"),
                "frequencies": FREQUENCIES, "routes": ROUTES, "urgency": URGENCY,
                "departments": sorted(d for d in policies()["general_information"]["departments"] if d not in ("Anesthesiology",))}
    return cache.cached("clinical_catalogues", run, ttl=3600)


def _find(items: list[dict], key: str, value: str) -> dict | None:
    v = (value or "").strip().lower()
    return next((x for x in items if (x.get(key) or "").lower() == v), None)


def _closest(items: list[dict], value: str, n: int = 4) -> list[str]:
    v = (value or "").strip().lower()
    return [x["name"] for x in items if v and v[:4] in (x["name"] or "").lower()][:n]


# Drug classes for allergy checks: an allergy to the class (as written in the record or reported by the patient) also matches
# every member, and some related classes get a cross-reactivity caution. Matching is on explicit drug names, never on
# fragments like "sulph", so ferrous sulphate or clopidogrel bisulfate are not flagged as sulfonamides.
ALLERGY_CLASSES = [
    (("penicillin", "amoxicillin", "ampicillin"), ("amoxicillin", "ampicillin", "penicillin", "piperacillin", "cloxacillin", "flucloxacillin"), "penicillin-class antibiotic", ""),
    (("penicillin", "amoxicillin", "ampicillin"), ("cefalexin", "cefixime", "ceftriaxone", "cefazolin", "cefuroxime", "cefpodoxime", "meropenem"), "",
     "possible cross-reactivity with the recorded penicillin allergy - use with caution"),
    (("nsaid", "ibuprofen", "diclofenac", "painkiller"), ("aceclofenac", "diclofenac", "ibuprofen", "naproxen", "mefenamic", "ketorolac", "etoricoxib",
                                                          "nimesulide", "piroxicam", "aspirin", "acetylsalicylic"), "NSAID", ""),
    (("aspirin",), ("aspirin", "acetylsalicylic"), "aspirin", ""),
    (("aspirin",), ("aceclofenac", "diclofenac", "ibuprofen", "naproxen", "mefenamic", "ketorolac"), "", "NSAID cross-sensitivity possible with the recorded aspirin allergy"),
    (("sulfonamide", "sulfa drug", "sulpha drug", "sulfa ", "sulpha "), ("sulfamethoxazole", "cotrimoxazole", "co-trimoxazole", "sulfasalazine", "sulfadiazine"),
     "sulfonamide", ""),
]


def _allergy_match(allergy_text: str, names: set[str]) -> str:
    """'' if no match, otherwise how the medicine relates to the allergy."""
    al = f" {allergy_text.lower()} "
    for n in names:
        if n and (al.strip() in n or n.split()[0] in al):
            return "same medicine"
    for triggers, members, cls, caution in ALLERGY_CLASSES:
        if any(t in al for t in triggers) and any(m in n for n in names for m in members):
            return caution or f"{cls} - same drug class as the recorded allergy"
    return ""


def _allergy_hits(pid: str, med: dict) -> list[str]:
    hits = []
    names = {(med.get("name") or "").lower(), (med.get("generic") or "").lower()} - {""}
    for a in q("SELECT allergen, reaction, severity FROM patient_allergies WHERE user_id=? AND current_status != 'Resolved'", (pid,)):
        why = _allergy_match(a["allergen"] or "", names)
        if why:
            hits.append(f"{a['allergen']} allergy recorded ({a['reaction']}, {a['severity']}): {why}")
    intake = store.row("SELECT reported FROM patient_intake WHERE patient_id=?", (pid,))
    if intake:
        rep = (json.loads(intake["reported"] or "{}").get("allergies") or "").strip()
        why = _allergy_match(rep, names) if rep and rep.lower() not in ("none", "no", "nil", "no known allergies") else ""
        if why:
            hits.append(f"Patient-reported allergy (unverified): {rep}: {why}")
    return hits


def propose_consultation(user: dict, appointment_id: str, data: dict, origin: str = "ui", session_id: str = "") -> dict:
    ap = scheduling.get_appointment(appointment_id)
    if not ap:
        return {"ok": False, "errors": {"_": "Appointment not found."}}
    if user["role"] == "doctor" and ap["doctor_id"] != user.get("doctor_id"):
        store.audit("clinical.consultation", "denied", {"appointment_id": appointment_id}, user=user, domain="clinical", target_id=ap["patient_id"])
        return {"ok": False, "forbidden": True, "errors": {"_": "This appointment belongs to another doctor."}}
    if ap["status"] not in ("Patient Arrived", "In Consultation"):
        return {"ok": False, "errors": {"_": f"Consultation entries need the patient to be marked as arrived (current status: {ap['status']})."}}
    cat = catalogues()
    err: dict[str, str] = {}
    warn: list[str] = []
    notes = (data.get("notes") or "").strip()
    if len(notes) > 4000:
        err["notes"] = "Notes are limited to 4,000 characters."
    dx = []
    for i, d in enumerate(data.get("diagnoses") or []):
        hit = _find(cat["diagnoses"], "code", d.get("code") or "") or _find(cat["diagnoses"], "name", d.get("name") or d.get("code") or "")
        if not hit:
            err[f"diagnoses.{i}"] = f"'{d.get('code') or d.get('name')}' is not in the ICD-10 catalogue (diagnoses.csv)."
        else:
            dx.append({"code": hit["code"], "name": hit["name"], "category": hit["category"], "status": d.get("status") or "Provisional"})
    rx = []
    for i, m in enumerate(data.get("prescriptions") or []):
        hit = _find(cat["medications"], "name", m.get("medication_name") or "")
        if not hit:
            close = _closest(cat["medications"], m.get("medication_name") or "")
            err[f"prescriptions.{i}"] = f"'{m.get('medication_name')}' is not in the hospital formulary." + (f" Did you mean: {', '.join(close)}?" if close else "")
            continue
        try:
            days = int(m.get("duration_days") or 0)
            assert 1 <= days <= 365
        except (ValueError, AssertionError):
            err[f"prescriptions.{i}.duration_days"] = "Duration must be 1-365 days."
            continue
        if not (m.get("dosage") or "").strip():
            err[f"prescriptions.{i}.dosage"] = "Dosage is required (e.g. '1 tablet')."
            continue
        if m.get("frequency") not in FREQUENCIES:
            err[f"prescriptions.{i}.frequency"] = f"Frequency must be one of: {', '.join(FREQUENCIES)}."
            continue
        route = m.get("route") or hit["route"] or "Oral"
        if route not in ROUTES:
            err[f"prescriptions.{i}.route"] = f"Route must be one of: {', '.join(ROUTES)}."
            continue
        rx.append({"medication_name": hit["name"], "generic_name": hit["generic"], "strength": (m.get("strength") or hit["strength"] or "")[:40],
                   "dosage": m["dosage"].strip()[:60], "frequency": m["frequency"], "route": route, "duration_days": days,
                   "instructions": (m.get("instructions") or "")[:200]})
        for h in _allergy_hits(ap["patient_id"], {"name": hit["name"], "generic": hit["generic"]}):
            warn.append(f"{hit['name']}: {h}")
    labs = []
    for i, t in enumerate(data.get("lab_requests") or []):
        hit = _find(cat["lab_tests"], "name", t.get("test_name") or "") or _find(cat["lab_tests"], "code", t.get("test_name") or "")
        if not hit:
            err[f"lab_requests.{i}"] = f"'{t.get('test_name')}' is not a test offered by the laboratory."
            continue
        labs.append({"test_name": hit["name"], "test_code": hit["code"], "urgency": t.get("urgency") if t.get("urgency") in URGENCY else "Routine",
                     "notes": (t.get("notes") or "")[:200], "status": "Requested"})
    ref = None
    r = data.get("referral") or {}
    if r.get("to_department"):
        if r["to_department"] not in cat["departments"]:
            err["referral.to_department"] = "Unknown department."
        elif not (r.get("reason") or "").strip():
            err["referral.reason"] = "A referral needs a reason."
        else:
            to_doc = scheduling.doctor(r["to_doctor_id"]) if r.get("to_doctor_id") else None
            if r.get("to_doctor_id") and (not to_doc or to_doc["department"] != r["to_department"] or to_doc["doctor_status"] != "Active"):
                err["referral.to_doctor_id"] = "Referred doctor must be an active doctor in that department."
            else:
                ref = {"to_department": r["to_department"], "to_doctor_id": to_doc["doctor_id"] if to_doc else "", "to_doctor_name": to_doc["doctor_name"] if to_doc else "",
                       "reason": r["reason"].strip()[:300], "priority": r.get("priority") if r.get("priority") in ("Routine", "Urgent") else "Routine"}
    fu = None
    f = data.get("follow_up") or {}
    if f.get("appt_date"):
        clean, berr = scheduling.validate_booking(ap["patient_id"], ap["doctor_id"], f["appt_date"], f.get("appt_time", ""))
        if berr:
            err.update({f"follow_up.{k}": v for k, v in berr.items()})
        elif clean["appt_date"] <= ap["appt_date"]:
            err["follow_up.appt_date"] = "The follow-up must be after this appointment."
        else:
            fu = {"appt_date": clean["appt_date"], "appt_time": clean["appt_time"], "duration_min": clean["duration_min"],
                  "reason": (f.get("reason") or f"Follow-up of {ap['appointment_id']}" + (f": {dx[0]['name']}" if dx else ""))[:300]}
    complete = bool(data.get("complete"))
    if not (notes or dx or rx or labs or ref or fu or complete):
        err["_"] = "Nothing to save: add notes, a diagnosis, a prescription, a lab request, a referral or a follow-up."
    if complete and not (notes or dx):
        err["notes"] = "Add consultation notes or a diagnosis before completing the consultation."
    if err:
        return {"ok": False, "errors": err}
    payload = {"appointment_id": appointment_id, "patient_id": ap["patient_id"], "doctor_id": ap["doctor_id"], "notes": notes, "diagnoses": dx,
               "prescriptions": rx, "lab_requests": labs, "referral": ref, "follow_up": fu, "complete": complete}
    fields = [{"label": "Patient", "value": f"{ap['patient_name']} ({ap['patient_id']})"}, {"label": "Appointment", "value": f"{ap['appointment_id']} · {ap['appt_date']} {ap['appt_time']}"}]
    if notes:
        fields.append({"label": "Consultation notes", "value": notes[:600]})
    fields += [{"label": "Diagnosis", "value": f"{d['name']} ({d['code']}) - {d['status']}"} for d in dx]
    fields += [{"label": "Prescription", "value": f"{m['medication_name']} {m['strength']} · {m['dosage']} · {m['frequency']} · {m['route']} · {m['duration_days']} days"} for m in rx]
    fields += [{"label": "Lab request", "value": f"{t['test_name']} ({t['urgency']})"} for t in labs]
    if ref:
        fields.append({"label": "Referral", "value": f"{ref['to_department']}{' - ' + ref['to_doctor_name'] if ref['to_doctor_name'] else ''}: {ref['reason']}"})
    if fu:
        fields.append({"label": "Follow-up", "value": f"{fu['appt_date']} {fu['appt_time']} (pending confirmation by reception)"})
    if complete:
        fields.append({"label": "Appointment status", "value": f"{ap['status']} → Completed"})
    preview = {"title": "Confirm consultation record", "summary": f"Clinical entry for {ap['patient_name']} by {ap['doctor_name']}", "fields": fields, "warnings": warn}
    return actions.propose("clinical", "consultation", user, payload, preview, before={"status": ap["status"]}, target_id=ap["patient_id"], origin=origin,
                           session_id=session_id)


def _exec_consultation(a: dict, user: dict) -> dict:
    p = a["payload"]
    with store.tx() as c:
        ap = c.execute("SELECT * FROM appointments WHERE appointment_id=?", (p["appointment_id"],)).fetchone()
        if not ap or ap["status"] != a["before"]["status"]:
            raise ValueError("The appointment status changed after this entry was prepared. Please review it again.")
        if user["role"] == "doctor" and ap["doctor_id"] != user.get("doctor_id"):
            raise ValueError("This appointment belongs to another doctor.")
        cid = store.next_id(c, "consultations", "consultation_id", "CNS", 6)
        fu_id = None
        if p["follow_up"]:
            why = scheduling.slot_check(ap["doctor_id"], date.fromisoformat(p["follow_up"]["appt_date"]), p["follow_up"]["appt_time"])
            if why:
                raise ValueError(f"Follow-up slot: {why}")
            fu_id = scheduling.insert_appointment(c, {"patient_id": ap["patient_id"], "patient_name": ap["patient_name"], "doctor_id": ap["doctor_id"],
                                                      "doctor_name": ap["doctor_name"], "department": ap["department"], **p["follow_up"],
                                                      "appointment_type": "Follow-up", "booking_source": "doctor-follow-up", "status": "Pending Confirmation",
                                                      "previous_diagnosis_code": p["diagnoses"][0]["code"] if p["diagnoses"] else "",
                                                      "previous_diagnosis": p["diagnoses"][0]["name"] if p["diagnoses"] else "",
                                                      "allocation_reason": f"Follow-up scheduled by the treating doctor during {ap['appointment_id']}."}, user)
            store.notify(store.users_with_role("receptionist", c), "appointment", f"Follow-up to confirm: {ap['patient_name']}",
                         f"{p['follow_up']['appt_date']} {p['follow_up']['appt_time']} with {ap['doctor_name']}", f"#/appointments/{fu_id}", c=c)
        c.execute("INSERT INTO consultations VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                  (cid, ap["appointment_id"], ap["patient_id"], ap["doctor_id"], store.now_str(), p["notes"], json.dumps(p["diagnoses"], ensure_ascii=False),
                   json.dumps(p["prescriptions"], ensure_ascii=False), json.dumps(p["lab_requests"], ensure_ascii=False),
                   json.dumps(p["referral"], ensure_ascii=False) if p["referral"] else "", fu_id, user["username"]))
        if p["complete"]:
            c.execute("UPDATE appointments SET status='Completed', completed_at=?, updated_at=? WHERE appointment_id=?", (store.now_str(), store.now_str(), ap["appointment_id"]))
        elif ap["status"] == "Patient Arrived":
            c.execute("UPDATE appointments SET status='In Consultation', updated_at=? WHERE appointment_id=?", (store.now_str(), ap["appointment_id"]))
        if p["referral"] and p["referral"].get("to_doctor_id"):
            ru = store.user_for_doctor(p["referral"]["to_doctor_id"], c)
            if ru:
                store.notify([ru], "referral", f"Referral: {ap['patient_name']} ({ap['patient_id']})", f"From {ap['doctor_name']}: {p['referral']['reason'][:100]}", "", c=c)
    return {"operation": "consultation saved", "consultation_id": cid, "target_id": ap["patient_id"], "appointment_id": ap["appointment_id"],
            "follow_up_appointment_id": fu_id, "completed": p["complete"]}


actions.register("clinical", "consultation", ("clinical.write",), _exec_consultation, "Consultation record")


def consultations_for(pid: str) -> list[dict]:
    out = store.rows("SELECT * FROM consultations WHERE patient_id=? ORDER BY created_at DESC", (pid,))
    names = {r["doctor_id"]: r["doctor_name"] for r in q("SELECT doctor_id, doctor_name FROM doctors")}
    for r in out:
        for k in ("diagnoses", "prescriptions", "lab_requests"):
            r[k] = json.loads(r[k] or "[]")
        r["referral"] = json.loads(r["referral"]) if r["referral"] else None
        r["doctor_name"] = names.get(r["doctor_id"], r["doctor_id"])
    return out


def intake_for(pid: str) -> dict | None:
    r = store.row("SELECT * FROM patient_intake WHERE patient_id=?", (pid,))
    if r:
        r["reported"] = json.loads(r["reported"] or "{}")
        r["verified"] = False
        r["label"] = "Patient-reported at registration - not clinically verified"
    return r


def appointment_context(ap: dict) -> dict:
    """What the treating doctor sees for one appointment: relevant history, previous prescriptions and labs."""
    pid = ap["patient_id"]
    conds = scheduling.previous_conditions(pid)
    rel_code = ap.get("previous_diagnosis_code")
    words = {w for w in re.findall(r"[a-z]{5,}", (ap.get("reason") or "").lower())}
    relevant = [c for c in conds if c["code"] == rel_code or any(w in (c["diagnosis"] or "").lower() for w in words)]
    return {"conditions": conds[:20], "relevant_conditions": relevant,
            "recent_visits": q("""SELECT visit_date, visit_type, department, diagnosis, diagnosis_code, doctor_id, treatment_plan FROM medical_history
                                  WHERE user_id=? ORDER BY visit_date DESC LIMIT 8""", (pid,)),
            "active_medications": q("""SELECT medication_name, strength, dosage, frequency, start_date, reason_for_prescription FROM medications
                                       WHERE user_id=? AND medication_status='Active' ORDER BY start_date DESC""", (pid,)),
            "recent_prescriptions": q("""SELECT medication_name, strength, frequency, start_date, end_date, medication_status FROM medications
                                         WHERE user_id=? ORDER BY start_date DESC LIMIT 12""", (pid,)),
            "recent_labs": q("""SELECT test_date, test_name, parameter, result_value, unit, abnormal_flag FROM lab_reports WHERE user_id=?
                                ORDER BY test_date DESC, test_name LIMIT 25""", (pid,)),
            "allergies": q("SELECT allergen, reaction, severity, current_status FROM patient_allergies WHERE user_id=?", (pid,)),
            "intake": intake_for(pid), "portal_consultations": consultations_for(pid)[:5]}
