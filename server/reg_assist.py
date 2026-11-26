"""AI Patient Registration Assistant: tools and server-side registration draft for the receptionist's voice session.

The draft lives on the server (one per voice session) and mirrors the visible form both ways:
  model tool update_registration_form  -> draft -> "form_update" event -> the form fills in
  receptionist edits the form           -> "form_patch" message -> draft -> the model is told what changed
Identification shows masked identities only; the record is opened for scheduling only after a second factor
(date of birth or registered mobile) is verified. The model can prepare a registration / appointment, but only a
Confirm click on the screen saves it.
"""
from __future__ import annotations

import time
from datetime import date
from typing import Any

from . import registration, scheduling, store
from .hospital import hospital_policy, norm_pid

S, O, I, B = "STRING", "OBJECT", "INTEGER", "BOOLEAN"


def _p(t: str, d: str, **kw: Any) -> dict:
    return {"type": t, "description": d, **kw}


FORM_FIELDS = {
    "full_name": _p(S, "Patient's full name if given in one go, e.g. 'Rahul Patel'."), "first_name": _p(S, "First name."), "last_name": _p(S, "Last name / surname."),
    "date_of_birth": _p(S, "Date of birth as YYYY-MM-DD (convert spoken dates, e.g. '15 August 1998' -> 1998-08-15)."),
    "gender": _p(S, "Male, Female or Other."), "phone_number": _p(S, "10-digit mobile number, digits only."), "email": _p(S, "Email, if the patient has one."),
    "blood_group": _p(S, "A+, A-, B+, B-, AB+, AB-, O+ or O- (empty if unknown)."), "address_line": _p(S, "House / street / area."),
    "city": _p(S, "City."), "state": _p(S, "State, e.g. Maharashtra, Gujarat."), "postal_code": _p(S, "6-digit PIN code."),
    "marital_status": _p(S, "Single, Married, Widowed, Divorced."), "occupation": _p(S, "Occupation."),
    "emergency_contact": _p(S, "Name, relation and phone of an emergency contact."), "preferred_language": _p(S, "Language the patient prefers."),
    "insurance_provider": _p(S, "Insurance company, if insured."), "insurance_policy_id": _p(S, "Insurance policy number."),
    "known_conditions": _p(S, "Existing conditions the patient REPORTS (not verified)."), "allergies": _p(S, "Allergies the patient reports."),
    "current_medications": _p(S, "Medicines the patient currently takes (as reported)."), "previous_surgeries": _p(S, "Previous surgeries (as reported)."),
    "medical_history_notes": _p(S, "Any other history the patient mentions."),
    "reason_for_visit": _p(S, "Why the patient came today, in the patient's words (do not diagnose)."),
    "preferred_department": _p(S, "Department the patient asks for, if any."), "preferred_doctor": _p(S, "Doctor name or ID the patient asks for, if any."),
    "preferred_date": _p(S, "Preferred appointment date YYYY-MM-DD (or 'today' / 'tomorrow')."), "preferred_time": _p(S, "Preferred time HH:MM (24h)."),
}
VISIT_KEYS = ["reason_for_visit", "preferred_department", "preferred_doctor", "preferred_date", "preferred_time"]

DECLARATIONS = [
    {"name": "update_registration_form", "description": "Save details the patient just gave into the on-screen registration form (call after EVERY answer, with only the new "
                                                       "values). Returns validation errors, still-missing required fields and possible duplicate records.",
     "parameters": {"type": O, "properties": dict(FORM_FIELDS)}},
    {"name": "identify_patient", "description": "Look up a patient who says they visited before, by patient ID, registered mobile number, or full name + date of birth. "
                                               "Returns MASKED identities only. Never pick one of several matches yourself.",
     "parameters": {"type": O, "properties": {"patient_id": _p(S, "Patient ID like PAT000123."), "mobile": _p(S, "Registered 10-digit mobile."),
                                              "name": _p(S, "First and last name."), "date_of_birth": _p(S, "YYYY-MM-DD")}}},
    {"name": "verify_patient", "description": "Verify a matched patient's identity with a second detail the PATIENT tells you (date of birth or registered mobile). "
                                             "Only after verification do you get their previous conditions and doctors for scheduling.",
     "parameters": {"type": O, "properties": {"patient_id": _p(S, "Patient ID from identify_patient."), "date_of_birth": _p(S, "YYYY-MM-DD as told by the patient."),
                                              "mobile": _p(S, "Mobile as told by the patient.")}, "required": ["patient_id"]}},
    {"name": "recommend_doctor", "description": "Recommend a department, doctor and appointment slot from the reason for the visit (and, for a verified returning patient, "
                                               "their previous conditions and doctors). Detects emergencies. Shows the recommendation and alternatives on screen.",
     "parameters": {"type": O, "properties": {"reason": _p(S, "Reason for the visit in the patient's words."), "department": _p(S, "Department only if the patient asked for one."),
                                              "follow_up_code": _p(S, "ICD code of the previous condition if this is a follow-up for it."),
                                              "preferred_date": _p(S, "YYYY-MM-DD, 'today' or 'tomorrow'."), "preferred_time": _p(S, "HH:MM 24h."),
                                              "preferred_doctor": _p(S, "Doctor ID if the patient asked for a specific doctor.")}}},
    {"name": "choose_slot", "description": "Select a different doctor / slot (e.g. an alternative from recommend_doctor that the patient prefers).",
     "parameters": {"type": O, "properties": {"doctor_id": _p(S, "DOC0012"), "date": _p(S, "YYYY-MM-DD"), "time": _p(S, "HH:MM")}, "required": ["doctor_id", "date", "time"]}},
    {"name": "check_doctor_availability", "description": "Which doctors of a department are working on a date, with free slots and next free time.",
     "parameters": {"type": O, "properties": {"department": _p(S, "Department."), "date": _p(S, "YYYY-MM-DD (default today).")}}},
    {"name": "prepare_confirmation", "description": "When all required details and the slot are settled: prepare the registration (new patient, with the appointment) or "
                                                   "the appointment (verified returning patient). A confirmation screen appears; the receptionist must click Confirm. "
                                                   "Nothing is saved before that click.",
     "parameters": {"type": O, "properties": {"include_appointment": _p(B, "False to register without booking (default true).")}}},
    {"name": "hospital_policy", "description": "Hospital rules: registration documents and fee, appointment rules, cancellation, emergency policy, visiting hours.",
     "parameters": {"type": O, "properties": {"topic": _p(S, "Topic.")}, "required": ["topic"]}},
]
TOOL_NAMES = {d["name"] for d in DECLARATIONS}


class RegistrationDraft:
    def __init__(self, user: dict, session_id: str = ""):
        self.user = user
        self.session_id = session_id
        self.fields: dict[str, str] = {}
        self.visit: dict[str, str] = {}
        self.patient_type = "unknown"         # new | existing
        self.existing: dict | None = None     # verified booking context
        self.allocation: dict | None = None
        self.selected: dict | None = None
        self.action_id: str | None = None

    def snapshot(self) -> dict:
        return {"fields": self.fields, "visit": self.visit, "patient_type": self.patient_type, "selected": self.selected,
                "existing": self.existing and self.existing["patient"], "action_id": self.action_id}

    # ---- form sync
    def _current_name(self) -> str:
        if self.patient_type == "existing" and self.existing:
            return self.existing["patient"]["name"]
        return f"{self.fields.get('first_name', '')} {self.fields.get('last_name', '')}".strip()

    def _start_new_person(self) -> None:
        """A clearly different person's name arrived: never carry over the previous person's details, verification or slot."""
        self.fields, self.visit = {}, {}
        self.patient_type, self.existing, self.allocation, self.selected, self.action_id = "new", None, None, None, None
        self.switched = True

    def patch(self, values: dict) -> dict:
        import difflib
        reg = {k: v for k, v in values.items() if k in FORM_FIELDS and k not in VISIT_KEYS and v not in (None,)}
        visit = {k: str(v) for k, v in values.items() if k in VISIT_KEYS and v not in (None,)}
        clean, err = registration.normalise(reg) if reg else ({}, {})
        self.switched = False
        new_name = f"{clean.get('first_name', '')} {clean.get('last_name', '')}".strip()
        cur = self._current_name()
        if new_name and cur and difflib.SequenceMatcher(None, new_name.lower(), cur.lower()).ratio() < 0.6 and (
                "first_name" in clean or self.patient_type == "existing"):
            self._start_new_person()
        for k in reg:
            if k in err:
                continue
            if k == "full_name":
                for kk in ("first_name", "last_name"):
                    if kk in clean:
                        self.fields[kk] = clean[kk]
            elif k in clean:
                self.fields[k] = clean[k]
            elif reg[k] == "":
                self.fields.pop(k, None)
        self.visit.update(visit)
        if self.fields:
            self.patient_type = "new" if self.patient_type == "unknown" else self.patient_type
        return {"errors": err}

    def status(self) -> dict:
        v = registration.validate_registration(self.fields)
        return {"missing_required": [m["label"] for m in v["missing"]], "field_errors": v["errors"], "duplicates": v["duplicates"],
                "complete": v["complete"]}


def run(name: str, args: dict, draft: RegistrationDraft, emit) -> dict:
    """Execute one registration tool. `emit(event_dict)` pushes UI events (called from a worker thread via the bridge)."""
    user = draft.user
    args = {k: v for k, v in (args or {}).items() if v not in (None, "")}
    if name == "update_registration_form":
        res = draft.patch(args)
        st = draft.status()
        emit({"type": "form_update", "source": "assistant", **draft.snapshot(), "switched": getattr(draft, "switched", False), "errors": {**st["field_errors"], **res["errors"]},
              "missing": st["missing_required"], "duplicates": st["duplicates"]})
        out = {"saved": sorted(args), "invalid": res["errors"], "missing_required": st["missing_required"],
               "registering": f"NEW patient {draft.fields.get('first_name', '')} {draft.fields.get('last_name', '')}".strip()}
        if getattr(draft, "switched", False):
            out["note"] = ("These details belong to a different person, so a fresh NEW-patient registration was started: the previous person's details, "
                           "verification and slot were cleared. Ask for the reason for visit again for this person.")
        if st["duplicates"]["exact"]:
            out["duplicate"] = st["duplicates"]["exact"]
            out["instructions"] = ("A patient with the same name and date of birth is ALREADY registered. Do not create a new record: tell the receptionist and "
                                   "switch to the existing-patient flow (verify_patient with that ID).")
        elif st["duplicates"]["possible"]:
            out["possible_existing"] = st["duplicates"]["possible"][:3]
            out["instructions"] = "Same mobile/email as another patient (could be family). Ask if they have visited before; if not, continue."
        elif res["errors"]:
            out["instructions"] = "Some values were invalid - ask again for those."
        else:
            out["instructions"] = ("Ask for the next missing item, one question at a time." if st["missing_required"] else
                                   "Required details are complete. Collect the reason for visit, then call recommend_doctor.")
        return out
    if name == "identify_patient":
        r = registration.identify(patient_id=args.get("patient_id", ""), mobile=args.get("mobile", ""), name=args.get("name", ""),
                                  date_of_birth=args.get("date_of_birth", ""), user=user)
        emit({"type": "identify_result", **r})
        if r.get("ok") and r["matches"]:
            r["instructions"] = ("Ask the patient for their date of birth (or registered mobile) and call verify_patient. "
                                 + ("Several patients match: ask for the patient ID or date of birth; never choose one yourself." if len(r["matches"]) > 1 else ""))
        return r
    if name == "verify_patient":
        r = registration.verify(args.get("patient_id", ""), date_of_birth=args.get("date_of_birth", ""), mobile=args.get("mobile", ""), user=user)
        if r.get("verified"):
            draft.patient_type, draft.existing, draft.selected, draft.allocation = "existing", r, None, None
            emit({"type": "patient_verified", "context": r})
            pc = r["previous_conditions"][:6]
            return {"verified": True, "patient": r["patient"], "previous_conditions": [{k: c[k] for k in ("code", "diagnosis", "department", "last_visit", "doctor_name")} for c in pc],
                    "upcoming_appointments": [a for a in r["appointments"] if a["status"] in ("Confirmed", "Pending Confirmation")][:3],
                    "instructions": "Ask the reason for today's visit and whether it is a follow-up for one of these conditions, then call recommend_doctor."}
        emit({"type": "verify_failed", "patient_id": args.get("patient_id")})
        return r
    if name == "recommend_doctor":
        reason = args.get("reason") or draft.visit.get("reason_for_visit", "")
        if reason:
            draft.visit["reason_for_visit"] = reason
        for k_src, k_dst in (("preferred_date", "preferred_date"), ("preferred_time", "preferred_time"), ("department", "preferred_department")):
            if args.get(k_src):
                draft.visit[k_dst] = args[k_src]
        pid = draft.existing["patient"]["patient_id"] if draft.patient_type == "existing" and draft.existing else None
        age = None
        if not pid and draft.fields.get("date_of_birth"):
            age = registration.age_on(date.fromisoformat(draft.fields["date_of_birth"]))
        pref_doc = args.get("preferred_doctor") or ""
        if pref_doc and not pref_doc.upper().startswith("DOC"):
            from .doctor_admin import resolve_doctor
            rd = resolve_doctor(pref_doc)
            pref_doc = rd["doctor"]["doctor_id"] if "doctor" in rd else ""
        r = scheduling.recommend(patient_id=pid, reason=reason, department=args.get("department"), follow_up_code=args.get("follow_up_code"),
                                 preferred_date=draft.visit.get("preferred_date"), preferred_time=draft.visit.get("preferred_time"),
                                 preferred_doctor=pref_doc or None, age=age)
        draft.allocation = r
        if r.get("ok") and r.get("recommendation"):
            rec = r["recommendation"]
            draft.selected = {"doctor_id": rec["doctor"]["doctor_id"], "doctor_name": rec["doctor"]["doctor_name"], "department": rec["doctor"]["department"],
                              "appt_date": rec["date"], "appt_time": rec["time"], "allocation_reason": r["reason"],
                              "follow_up_code": (r.get("matched_condition") or {}).get("code") or "", "visit_type": r["visit_type"],
                              "previous_diagnosis": (r.get("matched_condition") or {}).get("diagnosis") or ""}
        else:
            draft.selected = None
        emit({"type": "allocation", "result": r, "selected": draft.selected, "visit": draft.visit})
        if not r.get("ok"):
            return r
        if r["status"] == "emergency":
            return {"emergency": True, "message": r["message"], "instructions": "Tell the receptionist calmly that this must go to the Emergency Department now; do not book a slot."}
        brief = {"emergency": False, "triage_note": "No emergency red-flag phrase in the reported reason; offer the appointment.",
                 "status": r["status"], "department": r["department"], "visit_type": r["visit_type"], "reason": r["reason"], "steps": r["steps"],
                 "recommendation": r["recommendation"] and {"doctor": r["recommendation"]["doctor"]["doctor_name"], "specialization": r["recommendation"]["doctor"]["specialization"],
                                                            "date": r["recommendation"]["date"], "time": r["recommendation"]["time"]},
                 "alternatives": [{"doctor_id": a["doctor"]["doctor_id"], "doctor": a["doctor"]["doctor_name"], "slot_on_date": a["slot_on_date"],
                                   "next": a["next_available"][:1]} for a in r["alternatives"][:4]],
                 "disclaimer": r["disclaimer"]}
        brief["instructions"] = ("Say the recommended doctor, date and time and the short reason; ask if that suits the patient. If yes and details are complete, "
                                 "call prepare_confirmation." if r["recommendation"] else "No slot found: offer the alternatives or escalate to the Super Admin.")
        return brief
    if name == "choose_slot":
        d = scheduling.doctor(args.get("doctor_id", "").upper())
        day = scheduling.parse_date(args.get("date"))
        t = scheduling.norm_time(args.get("time"))
        if not d or not day or not t:
            return {"error": "Give a valid doctor ID, date (YYYY-MM-DD) and time (HH:MM)."}
        why = scheduling.slot_check(d["doctor_id"], day, t)
        if why:
            return {"error": why, "next_available": scheduling.next_available(d["doctor_id"], day, 7, 3, t)}
        prev = draft.selected or {}
        draft.selected = {"doctor_id": d["doctor_id"], "doctor_name": d["doctor_name"], "department": d["department"], "appt_date": day.isoformat(),
                          "appt_time": t, "allocation_reason": f"Chosen by the patient/receptionist: {d['doctor_name']} ({d['specialization']}).",
                          "follow_up_code": prev.get("follow_up_code", ""), "visit_type": prev.get("visit_type", "New consultation"),
                          "previous_diagnosis": prev.get("previous_diagnosis", "")}
        emit({"type": "slot_selected", "selected": draft.selected})
        return {"selected": draft.selected}
    if name == "check_doctor_availability":
        day = scheduling.parse_date(args.get("date")) or date.today()
        board = scheduling.availability_board(day, args.get("department", ""))
        return {"date": day.isoformat(), "doctors": [{k: b[k] for k in ("doctor_id", "doctor_name", "specialization", "working", "free", "next_free", "note")} for b in board][:15]}
    if name == "prepare_confirmation":
        include = args.get("include_appointment", True) is not False
        sel = draft.selected if include else None
        reason = draft.visit.get("reason_for_visit", "")
        if draft.patient_type == "existing" and draft.existing:
            if not sel:
                return {"ok": False, "error": "No appointment slot selected yet - call recommend_doctor first."}
            p = draft.existing["patient"]
            res = scheduling.propose_book(user, patient_id=p["patient_id"], doctor_id=sel["doctor_id"], appt_date=sel["appt_date"], appt_time=sel["appt_time"],
                                          reason=reason, appointment_type=sel.get("visit_type") or "New consultation",
                                          previous_diagnosis_code=sel.get("follow_up_code", ""), previous_diagnosis=sel.get("previous_diagnosis", ""),
                                          booking_source="ai-voice-registration", allocation_reason=sel.get("allocation_reason", ""), origin="assistant",
                                          session_id=draft.session_id)
        else:
            appt = {**sel, "reason": reason} if sel else None
            res = registration.propose_register(user, draft.fields, appt, source="ai-voice-registration", origin="assistant", session_id=draft.session_id)
        if res.get("ok"):
            draft.action_id = res["action_id"]
            emit({"type": "pending_action", "action": res})
            res = {"ok": True, "action_id": res["action_id"], "summary": res.get("summary"),
                   "instructions": "Read out the key details briefly (name, date of birth, mobile, doctor, date and time) and ask the receptionist to check the "
                                   "screen and click 'Confirm Registration' (or Edit / Cancel). A spoken yes does NOT save anything."}
        else:
            emit({"type": "prepare_failed", "result": res})
            res["instructions"] = "Ask for the missing or invalid details (one at a time), update the form, then try again."
        return res
    if name == "hospital_policy":
        return hospital_policy(args.get("topic", "registration"))
    return {"error": f"Unknown tool {name}."}


def apply_form_patch(draft: RegistrationDraft, values: dict) -> str:
    """Receptionist edited the visible form. Returns a short system note for the model."""
    before = {**draft.fields, **draft.visit}
    draft.patch(values)
    after = {**draft.fields, **draft.visit}
    changed = {k: after.get(k, "") for k in set(before) | set(after) if before.get(k) != after.get(k)}
    if not changed:
        return ""
    return "(System: the receptionist edited the registration form on screen: " + "; ".join(f"{k}={v!r}" for k, v in sorted(changed.items())) + \
        ". Treat these as the correct values; do not ask for them again.)"


def apply_event(draft: RegistrationDraft, ev: dict) -> str:
    """UI actions outside the conversation (verify by click, slot chosen, prepared via button). Returns a system note."""
    kind = ev.get("event")
    if kind == "verified":
        pid = norm_pid(ev.get("patient_id"))
        ok = store.row("""SELECT 1 FROM audit_log WHERE user_id=? AND operation='patient.verify' AND result='verified' AND target_id=? AND ts >= ?""",
                       (draft.user["user_id"], pid, time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 900))))
        if not pid or not ok:
            return ""
        ctx = registration.booking_context(pid)
        draft.patient_type, draft.existing = "existing", {"verified": True, **ctx}
        return (f"(System: the receptionist verified returning patient {pid} ({ctx['patient']['name']}) on screen. Previous conditions: "
                + "; ".join(f"{c['diagnosis']} ({c['department']}, {c['doctor_name']})" for c in ctx["previous_conditions"][:5]) + ". Continue with the reason for the visit.)")
    if kind == "slot":
        d = scheduling.doctor(str(ev.get("doctor_id", "")))
        day = scheduling.parse_date(ev.get("date"))
        if not d or not day or scheduling.slot_check(d["doctor_id"], day, str(ev.get("time", ""))):
            return ""
        prev = draft.selected or {}
        draft.selected = {**prev, "doctor_id": d["doctor_id"], "doctor_name": d["doctor_name"], "department": d["department"], "appt_date": day.isoformat(),
                          "appt_time": ev["time"], "allocation_reason": ev.get("allocation_reason") or prev.get("allocation_reason", "")}
        return f"(System: the receptionist selected {d['doctor_name']} on {day.isoformat()} at {ev['time']} on screen.)"
    if kind == "new_patient":
        draft.patient_type, draft.existing = "new", None
        return "(System: the receptionist switched to NEW patient registration.)"
    if kind == "reset":
        draft.__init__(draft.user, draft.session_id)
        return "(System: the receptionist cleared the form to start a new registration. Greet the next patient.)"
    if kind == "confirmed" and ev.get("action_id"):
        from . import actions
        a = actions.get(str(ev["action_id"]))
        if not a or a["status"] != "executed" or a.get("user_id") != draft.user["user_id"] or a.get("session_id") == draft.session_id:
            return ""                                  # unknown / not executed / already announced by the confirm endpoint
        r = a["result"] or {}
        return (f"(System: the receptionist clicked CONFIRM on screen and it was saved: {r.get('operation')} "
                + ", ".join(f"{k}={r[k]}" for k in ("patient_id", "patient_name", "appointment_id") if r.get(k)) + ". Tell the patient in one short sentence.)")
    if kind == "prepared" and ev.get("action_id"):
        draft.action_id = ev["action_id"]
        return f"(System: the receptionist opened the confirmation screen ({ev['action_id']}). Wait for their click.)"
    return ""
