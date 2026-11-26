"""AI consultation scribe: the treating doctor dictates and the assistant fills the consultation form.

One server-side ConsultationDraft per voice session, bound to ONE appointment of the signed-in doctor:
  model tool update_consultation  -> draft -> "consult_form" event -> the form on screen fills in
  doctor edits the form           -> "consult_patch" message -> draft -> the model is told what changed
Diagnoses, medicines and lab tests are resolved against the hospital catalogues (ICD-10 list, formulary, lab tests);
an unclear name is never guessed - the candidates go back to the doctor. The assistant records what the doctor says,
never suggests a diagnosis or a medicine itself, and can only PREPARE the entry: the doctor's Confirm click saves it.
"""
from __future__ import annotations

import difflib
import re
from datetime import date, timedelta
from typing import Any

from . import actions, clinical, scheduling, store

S, O, I, B, A = "STRING", "OBJECT", "INTEGER", "BOOLEAN", "ARRAY"


def _p(t: str, d: str, **kw: Any) -> dict:
    return {"type": t, "description": d, **kw}


FREQ_ALIASES = {
    "Once daily": ["od", "qd", "once a day", "once daily", "daily", "1-0-0", "0-1-0", "ek baar", "din mein ek baar", "once"],
    "Twice daily": ["bd", "bid", "twice", "twice a day", "two times", "2 times", "1-0-1", "do baar", "morning and night", "morning and evening"],
    "Three times daily": ["tds", "tid", "thrice", "three times", "3 times", "1-1-1", "teen baar"],
    "Four times daily": ["qid", "qds", "four times", "4 times", "1-1-1-1"],
    "At bedtime": ["hs", "at night", "bedtime", "before sleep", "0-0-1", "raat ko"],
    "Every 8 hours": ["8 hourly", "every 8 hours", "q8h"],
    "Every 12 hours": ["12 hourly", "every 12 hours", "q12h"],
    "Once weekly": ["weekly", "once a week", "once weekly"],
    "As needed (SOS)": ["sos", "prn", "as needed", "when required", "if needed", "zarurat"],
}
LAB_ALIASES = {"cbc": "Complete Blood Count", "hemogram": "Complete Blood Count", "hba1c": "Glycated Haemoglobin (HbA1c)", "a1c": "Glycated Haemoglobin (HbA1c)",
               "tft": "Thyroid Function Test", "thyroid": "Thyroid Function Test", "kft": "Kidney Function Test", "rft": "Kidney Function Test",
               "lft": "Liver Function Test", "lipid": "Lipid Profile", "esr": "Erythrocyte Sedimentation Rate", "crp": "C-Reactive Protein",
               "urine routine": "Urine Routine & Microscopy", "urine r/m": "Urine Routine & Microscopy", "pt inr": "Prothrombin Time / INR", "inr": "Prothrombin Time / INR",
               "fbs ppbs": "Blood Sugar (Fasting & Post-prandial)", "blood sugar": "Blood Sugar (Fasting & Post-prandial)", "sugar": "Blood Sugar (Fasting & Post-prandial)",
               "troponin": "Cardiac Troponin I", "vitamin d": "Vitamin D (25-OH)", "vit d": "Vitamin D (25-OH)", "b12": "Vitamin B12", "psa": "Prostate Specific Antigen",
               "electrolytes": "Serum Electrolytes", "ferritin": "Serum Ferritin", "widal": "Widal Test", "dengue": "Dengue Serology", "malaria": "Malaria Parasite (Smear & Rapid Antigen)"}
DX_ALIASES = {"urti": "J06.9", "uri": "J06.9", "common cold": "J06.9", "viral urti": "J06.9", "htn": "I10", "hypertension": "I10", "high bp": "I10",
              "t2dm": "E11.9", "dm2": "E11.9", "type 2 diabetes": "E11.9", "type 2 dm": "E11.9", "diabetes": "E11.9", "dm": "E11.9", "t1dm": "E10.9",
              "type 1 diabetes": "E10.9", "oa knee": "M17.9", "knee oa": "M17.9", "knee osteoarthritis": "M17.9", "osteoarthritis knee": "M17.9",
              "osteoarthritis of knee": "M17.9", "uti": "N39.0", "gerd": "K21.9", "acid reflux": "K21.9", "copd": "J44.9", "ckd": "N18.3", "cad": "I25.1",
              "ihd": "I25.1", "af": "I48.9", "afib": "I48.9", "mi": "I21.9", "heart attack": "I21.9", "ccf": "I50.9", "chf": "I50.9", "aki": "N17.9",
              "pcos": "E28.2", "pcod": "E28.2", "bph": "N40", "tia": "G45.9", "stroke": "I63.9", "tb": "A15.0", "pulmonary tb": "A15.0", "ibs": "K58.9",
              "nafld": "K76.0", "fatty liver": "K76.0", "ra": "M06.9", "sle": "M32.9", "lbp": "M54.5", "back pain": "M54.5", "frozen shoulder": "M75.0",
              "viral fever": "B34.9", "fever": "B34.9", "gastro": "A09", "gastroenteritis": "A09", "age": "A09", "loose motions": "A09", "anemia": "D50.9",
              "anaemia": "D50.9", "ida": "D50.9", "hypothyroid": "E03.9", "hyperthyroid": "E05.9", "gdm": "O24.4", "adhd": "F90.0", "gad": "F41.1",
              "anxiety": "F41.1", "depression": "F32.9", "migraine": "G43.9", "covid": "U07.1", "dengue": "A90", "typhoid": "A01.0", "malaria": "B51.9",
              "kidney stone": "N20.0", "renal calculus": "N20.0", "gallstones": "K80.2", "piles": "K64.9", "cervical spondylosis": "M47.8",
              "dyslipidemia": "E78.5", "dyslipidaemia": "E78.5", "hyperlipidemia": "E78.5", "high cholesterol": "E78.5", "vitamin d deficiency": "E55.9",
              "b12 deficiency": "D51.9", "tonsillitis": "J03.9", "sinusitis": "J32.9", "allergic rhinitis": "J30.4", "bronchitis": "J20.9", "asthma": "J45.9",
              "pneumonia": "J18.9", "conjunctivitis": "H10.9", "cataract": "H25.9", "otitis media": "H66.9", "ankle sprain": "S93.4", "obesity": "E66.9",
              "insomnia": "G47.0", "epilepsy": "G40.9", "seizure disorder": "G40.9", "general checkup": "Z00.0", "health checkup": "Z00.0"}
BRANDS = {"dolo": "Paracetamol tablet", "crocin": "Paracetamol tablet", "calpol": "Paracetamol tablet", "pcm": "Paracetamol tablet",
          "augmentin": "Amoxicillin + clavulanate tablet", "clavam": "Amoxicillin + clavulanate tablet", "moxikind cv": "Amoxicillin + clavulanate tablet",
          "pan": "Pantoprazole tablet", "pantocid": "Pantoprazole tablet", "ecosprin": "Aspirin tablet (low dose)",
          "glycomet": "Metformin tablet", "thyronorm": "Levothyroxine tablet", "eltroxin": "Levothyroxine tablet", "montair": "Montelukast tablet",
          "azee": "Azithromycin tablet", "azithral": "Azithromycin tablet", "zerodol": "Aceclofenac tablet", "hifenac": "Aceclofenac tablet",
          "shelcal": "Calcium carbonate + vitamin D3 tablet", "asthalin": "Salbutamol inhaler", "telma": "Telmisartan tablet", "amlong": "Amlodipine tablet",
          "atorva": "Atorvastatin tablet", "levocet": "Levocetirizine tablet", "xyzal": "Levocetirizine tablet",
          "emeset": "Ondansetron tablet", "ondem": "Ondansetron tablet", "electral": "Oral rehydration salts", "ors": "Oral rehydration salts",
          "amaryl": "Glimepiride tablet", "flagyl": "Metronidazole injection/tablet", "wysolone": "Prednisolone tablet", "omnacortil": "Prednisolone tablet",
          "volini": "Diclofenac gel", "voveran gel": "Diclofenac gel", "lantus": "Insulin glargine injection", "novorapid": "Insulin aspart injection"}
UNIT_WORDS = ("tablet", "capsule", "syrup", "suspension", "cream", "gel", "ointment", "drops", "inhaler", "spray", "injection", "sachet", "solution", "lotion")

ITEM_DX = {"type": O, "properties": {"diagnosis": _p(S, "Diagnosis exactly as the doctor said it (name or ICD-10 code)."),
                                     "status": _p(S, "Provisional or Confirmed (default Provisional unless the doctor says confirmed).")}, "required": ["diagnosis"]}
ITEM_RX = {"type": O, "properties": {
    "medicine": _p(S, "Medicine name as dictated, e.g. 'paracetamol 650'."), "strength": _p(S, "Strength if said, e.g. '650 mg'."),
    "dosage": _p(S, "Dose per intake, e.g. '1 tablet', '2 puffs', '5 ml', 'apply thin layer'."),
    "frequency": _p(S, "Once daily, Twice daily, Three times daily, Four times daily, At bedtime, Every 8 hours, Every 12 hours, Once weekly or As needed (SOS). "
                       "Abbreviations like OD, BD, TDS, HS, SOS, 1-0-1 are accepted."),
    "duration_days": _p(S, "Duration, e.g. '5', '5 days', '2 weeks', '1 month'."), "route": _p(S, "Oral, Topical, Inhalation, ... (optional)."),
    "instructions": _p(S, "e.g. 'after food' (optional).")}, "required": ["medicine"]}
ITEM_LAB = {"type": O, "properties": {"test": _p(S, "Test as dictated, e.g. 'CBC', 'HbA1c', 'lipid profile'."), "urgency": _p(S, "Routine, Urgent or STAT.")},
            "required": ["test"]}

DECLARATIONS = [
    {"name": "patient_context", "description": "This patient's allergies, active medicines, relevant past conditions, recent abnormal labs and visits. Call when the doctor "
                                              "asks about the patient's history, last results or current medicines.", "parameters": {"type": O, "properties": {}}},
    {"name": "update_consultation", "description": "Write what the doctor dictated into the on-screen consultation form. Call after EVERY dictation with only the new "
                                                  "items. Returns the resolved entries, items that need clarification (with catalogue candidates), allergy warnings and "
                                                  "still-missing prescription details.",
     "parameters": {"type": O, "properties": {
         "notes_append": _p(S, "Clinical notes to ADD (history, examination, assessment, plan) in concise clinical English, as the doctor said them."),
         "notes_replace": _p(S, "Replace all notes (only when the doctor asks to rewrite the notes)."),
         "add_diagnoses": {"type": A, "items": ITEM_DX, "description": "Diagnoses the doctor stated."},
         "add_prescriptions": {"type": A, "items": ITEM_RX, "description": "Medicines the doctor prescribed."},
         "update_prescription": {"type": O, "properties": {"medicine": _p(S, "Medicine already on the form."), "dosage": _p(S, ""), "frequency": _p(S, ""),
                                                           "duration_days": _p(S, ""), "strength": _p(S, ""), "instructions": _p(S, ""), "route": _p(S, "")},
                                 "description": "Change details of a medicine already on the form (e.g. its missing duration)."},
         "add_lab_tests": {"type": A, "items": ITEM_LAB, "description": "Lab tests the doctor ordered."},
         "remove_diagnoses": {"type": A, "items": {"type": S}, "description": "Diagnoses to remove (name or code)."},
         "remove_medicines": {"type": A, "items": {"type": S}, "description": "Medicines to remove."},
         "remove_lab_tests": {"type": A, "items": {"type": S}, "description": "Lab tests to remove."},
         "referral_department": _p(S, "Department to refer to, e.g. Cardiology."), "referral_doctor": _p(S, "Doctor name or ID in that department (optional)."),
         "referral_reason": _p(S, "Reason for the referral."), "clear_referral": _p(B, "Remove the referral."),
         "follow_up_date": _p(S, "Follow-up date YYYY-MM-DD, or relative like 'in 2 weeks', 'after 10 days', 'tomorrow'."),
         "follow_up_time": _p(S, "Follow-up time HH:MM 24h (optional - the first free slot is chosen otherwise)."), "clear_follow_up": _p(B, "Remove the follow-up."),
         "mark_complete": _p(B, "True/false: mark the consultation as completed when saved.")}}},
    {"name": "search_catalogue", "description": "Search the hospital ICD-10 diagnosis list, formulary or lab test list when a name was unclear.",
     "parameters": {"type": O, "properties": {"kind": _p(S, "diagnosis, medicine or lab_test"), "query": _p(S, "What the doctor said.")}, "required": ["kind", "query"]}},
    {"name": "follow_up_slots", "description": "The doctor's own free OPD slots on a date (for choosing a follow-up time).",
     "parameters": {"type": O, "properties": {"date": _p(S, "YYYY-MM-DD or 'in 2 weeks'.")}, "required": ["date"]}},
    {"name": "prepare_consultation", "description": "When the doctor says they are done (or asks to save): prepare the consultation entry. A confirmation card appears; "
                                                   "the DOCTOR must click Confirm. Nothing is saved before that click.",
     "parameters": {"type": O, "properties": {}}},
]
TOOL_NAMES = {d["name"] for d in DECLARATIONS}


# ---------------------------------------------------------------- catalogue resolution
def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9+/ ]", " ", (s or "").lower())).strip()


STOP = {"of", "the", "and", "with", "without", "unspecified", "acute", "chronic", "a", "an", "for"}


def _tok_hit(t: str, nt: set[str]) -> bool:
    return t in nt or any((len(t) >= 4 and (n.startswith(t) or t.startswith(n) and len(n) >= 4)) or
                          (len(t) >= 6 and difflib.SequenceMatcher(None, t, n).ratio() >= 0.85) for n in nt)


def _score(query: str, name: str) -> float:
    """Token-based: every meaningful word the doctor said should appear in the catalogue name. Pure spelling similarity
    never auto-matches (it turned 'URTI' into 'Urticaria')."""
    qn, nn = _norm(query), _norm(name)
    if not qn or not nn:
        return 0.0
    if qn == nn:
        return 1.0
    qt = [t for t in qn.split() if t not in UNIT_WORDS and t not in STOP] or qn.split()
    nt = set(nn.split()) - set(UNIT_WORDS)
    return 0.95 * sum(_tok_hit(t, nt) for t in qt) / len(qt)


def resolve(kind: str, query: str) -> dict:
    """{'match': item} when one clear catalogue entry fits, else {'candidates': [...]}."""
    cat = clinical.catalogues()
    qv = (query or "").strip()
    if not qv:
        return {"candidates": []}
    if kind == "diagnosis":
        items, key = cat["diagnoses"], "name"
        code = DX_ALIASES.get(_norm(qv)) or re.sub(r"\s", "", qv).upper()
        hit = next((x for x in items if x["code"].upper() == code), None)
        if hit:
            return {"match": hit}
    elif kind == "medicine":
        items, key = cat["medications"], "name"
        qv = re.sub(r"\b\d+(\.\d+)?\s*(mg|mcg|g|ml|iu|%)?\b", " ", qv, flags=re.I).strip()   # strength is not part of the formulary name
        brand = BRANDS.get(_norm(qv)) or BRANDS.get(_norm(qv).split(" ")[0] if _norm(qv) else "")
        hit = next((x for x in items if brand and x["name"] == brand), None)
        if hit:
            return {"match": hit}
    else:
        items, key = cat["lab_tests"], "name"
        qv = re.sub(r"\b(tests?|levels?|report|checkup|check|karwao|karao|karna)\b", " ", qv, flags=re.I).strip() or qv   # generic words match every test
        alias = LAB_ALIASES.get(_norm(qv))
        if alias:
            qv = alias
        hit = next((x for x in items if (x.get("code") or "").lower() == qv.lower()), None)
        if hit:
            return {"match": hit}
    ranked = sorted(((_score(qv, x[key]), x) for x in items), key=lambda t: -t[0])
    top = [(s, x) for s, x in ranked[:6] if s >= 0.45]
    if top and (top[0][0] >= 0.99 or (top[0][0] >= 0.9 and (len(top) == 1 or top[0][0] - top[1][0] >= 0.2))):
        return {"match": top[0][1]}
    return {"candidates": [x[key] + (f" ({x['code']})" if kind == "diagnosis" else "") for _, x in top][:5]}


def norm_frequency(v: str) -> str | None:
    s = _norm(v)
    if not s:
        return None
    for f in clinical.FREQUENCIES:
        if s == _norm(f):
            return f
    for f, al in FREQ_ALIASES.items():
        al = [_norm(a) for a in al]
        if s in al or any(re.search(rf"(^|\s){re.escape(a)}($|\s)", s) for a in al if len(a) > 3):
            return f
    return None


def norm_days(v: Any) -> int | None:
    s = str(v or "").lower().strip()
    m = re.search(r"(\d+)\s*(day|din|week|hafta|month|mahina)?", s)
    if not m:
        return {"one week": 7, "a week": 7, "two weeks": 14, "one month": 30, "a month": 30}.get(s)
    n, unit = int(m.group(1)), m.group(2) or "day"
    return n * (7 if unit.startswith(("week", "hafta")) else 30 if unit.startswith(("month", "mahina")) else 1)


def rel_date(v: str, base: date) -> date | None:
    s = (v or "").lower().strip()
    m = re.search(r"(?:in|after|baad)?\s*(\d+)\s*(day|din|week|hafta|month|mahina)", s)
    if m:
        n = norm_days(m.group(0))
        return base + timedelta(days=n or 0)
    if s in ("next week", "agle hafte"):
        return base + timedelta(days=7)
    return scheduling.parse_date(s)


# ---------------------------------------------------------------- draft
class ConsultationDraft:
    def __init__(self, user: dict, session_id: str, appointment_id: str):
        self.user, self.session_id = user, session_id
        ap = scheduling.get_appointment(appointment_id or "")
        if not ap:
            raise PermissionError("Appointment not found.")
        if user.get("role") == "doctor" and ap["doctor_id"] != user.get("doctor_id"):
            raise PermissionError("This appointment belongs to another doctor.")
        if ap["status"] not in ("Patient Arrived", "In Consultation"):
            raise PermissionError(f"Mark the patient as arrived first (current status: {ap['status']}).")
        self.ap = ap
        self.notes = ""
        self.dx: list[dict] = []
        self.rx: list[dict] = []
        self.labs: list[dict] = []
        self.referral: dict | None = None
        self.follow_up: dict | None = None
        self.complete = True
        self.action_id: str | None = None

    # ---- serialisation shared with the page
    def state(self) -> dict:
        return {"notes": self.notes, "diagnoses": self.dx, "prescriptions": self.rx, "lab_requests": self.labs, "referral": self.referral,
                "follow_up": self.follow_up, "complete": self.complete}

    def payload(self) -> dict:
        p = {"notes": self.notes, "diagnoses": [{"code": d["code"], "status": d["status"]} for d in self.dx],
             "prescriptions": [{k: m.get(k, "") for k in ("medication_name", "strength", "dosage", "frequency", "route", "duration_days", "instructions")} for m in self.rx],
             "lab_requests": [{"test_name": t["test_name"], "urgency": t["urgency"]} for t in self.labs], "complete": self.complete}
        if self.referral:
            p["referral"] = {"to_department": self.referral["to_department"], "to_doctor_id": self.referral.get("to_doctor_id", ""), "reason": self.referral.get("reason", "")}
        if self.follow_up:
            p["follow_up"] = dict(self.follow_up)
        return p

    def missing(self) -> list[str]:
        out = []
        for m in self.rx:
            need = [k for k, lbl in (("dosage", "dose"), ("frequency", "frequency"), ("duration_days", "duration")) if not m.get(k)]
            if need:
                out.append(f"{m['medication_name']}: {', '.join(n if n != 'duration_days' else 'duration' for n in need)}")
        if self.referral and not self.referral.get("reason"):
            out.append("referral reason")
        if self.follow_up and not self.follow_up.get("appt_time"):
            out.append("follow-up time")
        return out

    def invalidate(self) -> bool:
        """The form changed after a confirmation card was prepared: withdraw that card so a stale version cannot be saved."""
        if not self.action_id:
            return False
        a = actions.get(self.action_id)
        aid, self.action_id = self.action_id, None
        if a and a["status"] == "pending":
            actions.cancel(aid, self.user, origin="assistant")
            return True
        return False

    # ---- items
    def add_dx(self, item: dict, notes: list) -> None:
        r = resolve("diagnosis", item.get("diagnosis") or item.get("code") or item.get("name") or "")
        if "match" not in r:
            notes.append({"unclear": "diagnosis", "said": item.get("diagnosis"), "candidates": r["candidates"] or "not in the hospital ICD-10 list"})
            return
        hit = r["match"]
        status = "Confirmed" if str(item.get("status", "")).lower().startswith("conf") else "Provisional"
        self.dx = [d for d in self.dx if d["code"] != hit["code"]] + [{"code": hit["code"], "name": hit["name"], "status": status}]

    def _rx_fields(self, m: dict, item: dict, notes: list) -> None:
        if item.get("strength"):
            m["strength"] = str(item["strength"])[:40]
        if item.get("dosage"):
            m["dosage"] = str(item["dosage"])[:60]
        if item.get("frequency"):
            f = norm_frequency(item["frequency"])
            if f:
                m["frequency"] = f
            else:
                notes.append({"unclear": "frequency", "medicine": m["medication_name"], "said": item["frequency"], "allowed": clinical.FREQUENCIES})
        if item.get("duration_days"):
            d = norm_days(item["duration_days"])
            if d and 1 <= d <= 365:
                m["duration_days"] = d
            else:
                notes.append({"unclear": "duration", "medicine": m["medication_name"], "said": item["duration_days"]})
        if item.get("route") in clinical.ROUTES:
            m["route"] = item["route"]
        if item.get("instructions"):
            m["instructions"] = str(item["instructions"])[:200]

    def add_rx(self, item: dict, notes: list) -> None:
        said = item.get("medicine") or item.get("medication_name") or ""
        r = resolve("medicine", said)
        if "match" not in r:
            notes.append({"unclear": "medicine", "said": said, "candidates": r["candidates"] or "not in the hospital formulary"})
            return
        hit = r["match"]
        m = next((x for x in self.rx if x["medication_name"] == hit["name"]), None)
        if not m:
            strength = re.search(r"\d+(\.\d+)?\s*(mg|mcg|g|ml|iu|%)", said, re.I)
            m = {"medication_name": hit["name"], "generic_name": hit.get("generic") or "", "strength": strength.group(0) if strength else (hit.get("strength") or ""),
                 "dosage": "", "frequency": "", "route": hit.get("route") or "Oral", "duration_days": "", "instructions": ""}
            low = hit["name"].lower()
            if not item.get("dosage") and (low.endswith("tablet") or low.endswith("capsule")):
                m["dosage"] = "1 " + low.split()[-1]
            self.rx.append(m)
            for w in clinical._allergy_hits(self.ap["patient_id"], {"name": hit["name"], "generic": hit.get("generic")}):
                notes.append({"ALLERGY_WARNING": f"{hit['name']}: {w}"})
        self._rx_fields(m, item, notes)

    def add_lab(self, item: dict, notes: list) -> None:
        r = resolve("lab_test", item.get("test") or item.get("test_name") or "")
        if "match" not in r:
            notes.append({"unclear": "lab test", "said": item.get("test"), "candidates": r["candidates"] or "not offered by the hospital laboratory"})
            return
        hit = r["match"]
        urg = next((u for u in clinical.URGENCY if u.lower() == str(item.get("urgency", "")).lower()), "Routine")
        self.labs = [t for t in self.labs if t["test_name"] != hit["name"]] + [{"test_name": hit["name"], "test_code": hit.get("code") or "", "urgency": urg}]

    def _remove(self, lst: list[dict], key: str, names: list[str], extra_key: str | None = None) -> list[dict]:
        out = lst
        for n in names or []:
            nn = _norm(n)
            out = [x for x in out if not (nn and (nn in _norm(x[key]) or (extra_key and nn == _norm(x.get(extra_key, "")))))]
        return out

    def set_referral(self, dept: str, doc: str, reason: str, notes: list) -> None:
        depts = clinical.catalogues()["departments"]
        if dept:
            hit = next((d for d in depts if _norm(d) == _norm(dept)), None) or next((d for d in depts if _norm(dept) in _norm(d) or _norm(d) in _norm(dept)), None)
            if not hit:
                close = difflib.get_close_matches(dept, depts, n=3, cutoff=0.5)
                notes.append({"unclear": "referral department", "said": dept, "candidates": close or depts})
                return
            self.referral = {"to_department": hit, "to_doctor_id": "", "to_doctor_name": "", "reason": (self.referral or {}).get("reason", "")}
        if not self.referral:
            if doc or reason:
                notes.append({"unclear": "referral", "said": "a referral needs a department"})
            return
        if doc:
            from .hospital import q
            docs = q("SELECT doctor_id, doctor_name FROM doctors WHERE department=? AND doctor_status='Active'", (self.referral["to_department"],))
            d = next((x for x in docs if x["doctor_id"].lower() == doc.strip().lower()), None) or next(
                (x for x in docs if _norm(doc).replace("dr ", "") in _norm(x["doctor_name"])), None)
            if d:
                self.referral.update(to_doctor_id=d["doctor_id"], to_doctor_name=d["doctor_name"])
            else:
                notes.append({"unclear": "referral doctor", "said": doc, "doctors_in_department": [x["doctor_name"] for x in docs]})
        if reason:
            self.referral["reason"] = reason.strip()[:300]

    def set_follow_up(self, when: str, at: str, notes: list) -> None:
        base = date.fromisoformat(self.ap["appt_date"])
        day = rel_date(when, base) if when else (date.fromisoformat(self.follow_up["appt_date"]) if self.follow_up else None)
        if not day:
            notes.append({"unclear": "follow-up date", "said": when})
            return
        if day <= base:
            notes.append({"problem": "The follow-up must be after today's appointment."})
            return
        ds = scheduling.day_slots(self.ap["doctor_id"], day)
        free = [s["time"] for s in ds["slots"] if s["available"]]
        if not ds["working"] or not free:
            nxt = scheduling.next_available(self.ap["doctor_id"], day, days=10, limit=3)
            notes.append({"problem": f"No free slot on {day.isoformat()}" + (f" ({ds.get('reason')})" if ds.get("reason") else ""),
                          "next_available": nxt})
            return
        t = (at or "").strip()
        if t and t not in free:
            near = sorted(free, key=lambda x: abs(int(x[:2]) * 60 + int(x[3:]) - (int(t[:2]) * 60 + int(t[3:5])) if re.match(r"\d\d:\d\d", t) else 0))[:3]
            notes.append({"problem": f"{t} is not free on {day.isoformat()}", "nearest_free": near})
            t = near[0]
        self.follow_up = {"appt_date": day.isoformat(), "appt_time": t or free[0]}

    def apply(self, args: dict) -> list:
        notes: list = []
        if args.get("notes_replace") is not None and str(args["notes_replace"]).strip():
            self.notes = str(args["notes_replace"]).strip()[:4000]
        if args.get("notes_append"):
            add = str(args["notes_append"]).strip()
            self.notes = (self.notes + ("\n" if self.notes else "") + add)[:4000]
        for d in args.get("add_diagnoses") or []:
            self.add_dx(d if isinstance(d, dict) else {"diagnosis": str(d)}, notes)
        for m in args.get("add_prescriptions") or []:
            self.add_rx(m if isinstance(m, dict) else {"medicine": str(m)}, notes)
        up = args.get("update_prescription") or {}
        if up.get("medicine"):
            r = resolve("medicine", up["medicine"])
            m = next((x for x in self.rx if "match" in r and x["medication_name"] == r["match"]["name"]), None) or next(
                (x for x in self.rx if _norm(up["medicine"]).split(" ")[0] in _norm(x["medication_name"])), None)
            if m:
                self._rx_fields(m, up, notes)
            else:
                notes.append({"problem": f"{up['medicine']} is not on the form; add it first."})
        for t in args.get("add_lab_tests") or []:
            self.add_lab(t if isinstance(t, dict) else {"test": str(t)}, notes)
        self.dx = self._remove(self.dx, "name", args.get("remove_diagnoses"), "code")
        self.rx = self._remove(self.rx, "medication_name", args.get("remove_medicines"))
        self.labs = self._remove(self.labs, "test_name", args.get("remove_lab_tests"))
        if args.get("clear_referral"):
            self.referral = None
        elif args.get("referral_department") or args.get("referral_doctor") or args.get("referral_reason"):
            self.set_referral(args.get("referral_department", ""), args.get("referral_doctor", ""), args.get("referral_reason", ""), notes)
        if args.get("clear_follow_up"):
            self.follow_up = None
        elif args.get("follow_up_date") or args.get("follow_up_time"):
            self.set_follow_up(args.get("follow_up_date", ""), args.get("follow_up_time", ""), notes)
        if args.get("mark_complete") is not None:
            self.complete = bool(args["mark_complete"])
        return notes

    def apply_ui(self, form: dict) -> bool:
        """The doctor edited the form on screen: take the visible values as the truth. Returns True if anything changed."""
        before = self.state()
        cat = clinical.catalogues()
        self.notes = str(form.get("notes") or "")[:4000]
        dx = []
        for d in form.get("diagnoses") or []:
            v = (d.get("code") or "").strip()
            hit = next((x for x in cat["diagnoses"] if x["code"].lower() == v.lower() or x["name"].lower() == v.lower()), None)
            if v:
                dx.append({"code": hit["code"] if hit else v, "name": hit["name"] if hit else v, "status": d.get("status") or "Provisional"})
        self.dx = dx
        old = {m["medication_name"]: m for m in self.rx}
        rx = []
        for m in form.get("prescriptions") or []:
            name = (m.get("medication_name") or "").strip()
            if not name:
                continue
            prev = old.get(name, {})
            rx.append({**prev, "medication_name": name, "dosage": m.get("dosage", ""), "frequency": m.get("frequency", ""),
                       "duration_days": norm_days(m.get("duration_days")) or "", "instructions": m.get("instructions", ""),
                       "strength": (m.get("strength") or "").strip()[:40] or prev.get("strength", ""), "route": prev.get("route", "Oral")})
        self.rx = rx
        self.labs = [{"test_name": t["test_name"].strip(), "test_code": "", "urgency": t.get("urgency") or "Routine"} for t in form.get("lab_requests") or [] if (t.get("test_name") or "").strip()]
        r = form.get("referral") or {}
        self.referral = ({"to_department": r["to_department"], "to_doctor_id": r.get("to_doctor_id", ""), "to_doctor_name": r.get("to_doctor_name", ""),
                          "reason": r.get("reason", "")} if r.get("to_department") else None)
        f = form.get("follow_up") or {}
        self.follow_up = {"appt_date": f["appt_date"], "appt_time": f.get("appt_time", "")} if f.get("appt_date") else None
        self.complete = bool(form.get("complete", True))
        return self.state() != before

    def summary(self) -> str:
        parts = []
        if self.notes:
            parts.append(f"notes: {self.notes[:300]!r}")
        if self.dx:
            parts.append("diagnoses: " + "; ".join(f"{d['name']} ({d['code']}, {d['status']})" for d in self.dx))
        if self.rx:
            parts.append("prescriptions: " + "; ".join(f"{m['medication_name']} {m.get('strength', '')} {m.get('dosage', '')} {m.get('frequency', '')} "
                                                       f"{m.get('duration_days', '')} days".replace("  ", " ") for m in self.rx))
        if self.labs:
            parts.append("lab tests: " + ", ".join(f"{t['test_name']} ({t['urgency']})" for t in self.labs))
        if self.referral:
            parts.append(f"referral: {self.referral['to_department']} {self.referral.get('to_doctor_name', '')} - {self.referral.get('reason', '')}")
        if self.follow_up:
            parts.append(f"follow-up: {self.follow_up['appt_date']} {self.follow_up.get('appt_time', '')}")
        parts.append("mark completed: " + ("yes" if self.complete else "no"))
        return "; ".join(parts)


# ---------------------------------------------------------------- tools
def patient_context(draft: ConsultationDraft) -> dict:
    ctx = clinical.appointment_context(draft.ap)
    ap = draft.ap
    return {"patient": f"{ap['patient_name']} ({ap['patient_id']})", "reason_for_visit": ap.get("reason"), "appointment_type": ap.get("appointment_type"),
            "allergies": [f"{a['allergen']} ({a['reaction']}, {a['severity']})" for a in ctx["allergies"]] or "none recorded",
            "patient_reported_UNVERIFIED": (ctx["intake"] or {}).get("reported") or {},
            "active_medicines": [f"{m['medication_name']} {m['strength']} {m['frequency']}" for m in ctx["active_medications"]] or "none",
            "relevant_conditions": [f"{c['diagnosis']} ({c['code']}), last {c['last_visit']}" for c in ctx["relevant_conditions"]],
            "all_conditions": [f"{c['diagnosis']} ({c['code']})" for c in ctx["conditions"][:10]],
            "recent_labs": [f"{r['test_date']} {r['parameter']}: {r['result_value']} {r['unit']} {r['abnormal_flag']}" for r in ctx["recent_labs"][:15]],
            "recent_visits": [f"{v['visit_date']} {v['department']}: {v['diagnosis']}" for v in ctx["recent_visits"][:5]],
            "previous_portal_consultations": [f"{c['created_at']}: " + ", ".join(d["name"] for d in c["diagnoses"]) for c in ctx["portal_consultations"][:3]]}


def run(name: str, args: dict, draft: ConsultationDraft, emit) -> dict:
    if name not in TOOL_NAMES:
        return {"error": f"Unknown tool {name}."}
    if name == "patient_context":
        return patient_context(draft)
    if name == "search_catalogue":
        kind = {"medicine": "medicine", "medication": "medicine", "drug": "medicine", "lab": "lab_test", "lab_test": "lab_test", "test": "lab_test"}.get(
            str(args.get("kind", "")).lower(), "diagnosis")
        r = resolve(kind, args.get("query", ""))
        return {"match": r["match"]} if "match" in r else {"candidates": r["candidates"]}
    if name == "follow_up_slots":
        day = rel_date(args.get("date", ""), date.fromisoformat(draft.ap["appt_date"]))
        if not day:
            return {"error": "Unclear date."}
        ds = scheduling.day_slots(draft.ap["doctor_id"], day)
        return {"date": day.isoformat(), "working": ds["working"], "reason": ds.get("reason", ""), "free": [s["time"] for s in ds["slots"] if s["available"]][:16]}
    if name == "update_consultation":
        withdrawn = draft.invalidate()
        notes = draft.apply(args)
        emit({"type": "consult_form", "state": draft.state(), "notes": notes, "withdrawn": withdrawn})
        out = {"form_now": draft.summary(), "still_missing": draft.missing()}
        if notes:
            out["needs_attention"] = notes
            out["instructions"] = ("Read any ALLERGY_WARNING aloud first. For unclear items ask the doctor to choose from the candidates - never pick one yourself. "
                                   "Ask for still-missing prescription details in one short question.")
        if withdrawn:
            out["note"] = "The earlier confirmation card was withdrawn because the entry changed; prepare again when the doctor is done."
        return out
    if name == "prepare_consultation":
        draft.invalidate()
        if draft.missing():
            return {"ok": False, "still_missing": draft.missing(), "instructions": "Ask the doctor for these details first."}
        res = clinical.propose_consultation(draft.user, draft.ap["appointment_id"], draft.payload(), origin="assistant", session_id=draft.session_id)
        if res.get("ok"):
            draft.action_id = res["action_id"]
            emit({"type": "pending_action", "action": res})
            return {"ok": True, "action_id": res["action_id"], "warnings": res.get("warnings", []),
                    "instructions": "Say it is ready for confirmation, mention any warnings, and ask the doctor to check the card and click Confirm. "
                                    "A spoken yes does NOT save it."}
        emit({"type": "prepare_failed", "result": res})
        return {**res, "instructions": "Explain the problems briefly and ask the doctor how to fix them."}
    return {"error": f"Unknown tool {name}."}


def apply_patch(draft: ConsultationDraft, form: dict) -> str:
    if not draft.apply_ui(form):
        return ""
    withdrawn = draft.invalidate()
    return ("(System: the doctor edited the consultation form on screen. It now contains: " + draft.summary() + ". Treat this as correct."
            + (" The earlier confirmation card was withdrawn because the entry changed." if withdrawn else "") + ")")


def apply_event(draft: ConsultationDraft, ev: dict) -> str:
    if ev.get("event") == "prepared" and ev.get("action_id"):
        a = actions.get(str(ev["action_id"]))
        if a and a.get("user_id") == draft.user["user_id"]:
            draft.action_id = a["action_id"]
            return "(System: the doctor opened the confirmation card on screen. Wait for their click.)"
    return ""
