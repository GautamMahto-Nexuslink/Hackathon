"""Read-only access layer over the generated files: everything about one patient, derived summaries.

Used by scripts/generate_patient_report.py and by the chatbot test-query generator, so expected
answers are always computed from the same files a chatbot would read.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import pandas as pd

from . import config

PATIENT_TABLES = ["medical_history", "lab_reports", "medications", "admissions", "surgeries", "patient_allergies", "family_history",
                  "mortality_records", "vital_signs", "imaging_reports", "referrals", "insurance_claims", "billing_records",
                  "patient_procedures", "vaccination_records", "patient_relationships"]
KEY_LAB_PARAMS = ["HbA1c", "Fasting blood glucose", "eGFR", "Serum creatinine", "TSH", "LDL cholesterol", "Haemoglobin", "Platelet count",
                  "NT-proBNP", "Troponin I", "Total PSA", "25-hydroxy vitamin D"]


class Store:
    def __init__(self, directory: Path | str | None = None):
        self.dir = Path(directory or config.OUT_DIR)
        self._t: dict[str, pd.DataFrame] = {}
        self._json: dict[str, object] = {}

    def t(self, name: str) -> pd.DataFrame:
        if name not in self._t:
            self._t[name] = pd.read_csv(self.dir / f"{name}.csv", dtype=str, keep_default_na=False)
        return self._t[name]

    def j(self, name: str):
        if name not in self._json:
            self._json[name] = json.loads((self.dir / f"{name}.json").read_text(encoding="utf-8"))
        return self._json[name]

    @lru_cache(maxsize=1)
    def _by_user_json(self):
        ds, notes = {}, {}
        for x in self.j("discharge_summaries"):
            ds.setdefault(x["patient_id"], []).append(x)
        for x in self.j("clinical_notes"):
            notes.setdefault(x["user_id"], []).append(x)
        return ds, notes

    def doctor_names(self) -> dict[str, str]:
        d = self.t("doctors")
        return dict(zip(d.doctor_id, d.doctor_name + " (" + d.specialization + ")"))

    def chronic_codes(self) -> set[str]:
        dx = self.t("diagnoses")
        return set(dx["ICD-10_code"][dx.chronic_or_acute == "Chronic"])

    # ---------------------------------------------------------------- bundle
    def patient(self, user_id: str) -> dict:
        pi = self.t("patient_index")
        row = pi[pi.user_id == user_id]
        if row.empty:
            raise KeyError(f"Patient {user_id} not found")
        b = {"patient": row.iloc[0].to_dict()}
        for name in PATIENT_TABLES:
            df = self.t(name)
            b[name] = df[df.user_id == user_id].copy()
        ds, notes = self._by_user_json()
        b["discharge_summaries"] = ds.get(user_id, [])
        b["clinical_notes"] = notes.get(user_id, [])
        return b

    # ---------------------------------------------------------------- derived views
    def conditions(self, b: dict) -> list[dict]:
        mh = b["medical_history"].sort_values("visit_date")
        chronic = self.chronic_codes()
        out = []
        for code, g in mh.groupby("diagnosis_code", sort=False):
            cat = g.diagnosis_category.iloc[0]
            if cat == "Preventive" or code in ("Z38.0",):
                continue
            last_status = g.condition_status.iloc[-1]
            episodes = int(g.condition_status.isin(["Active", "Active - admitted", "Newly diagnosed", "Known case - continuing treatment", "Fatal"]).sum())
            is_chronic = code in chronic
            resolved = last_status.startswith("Resolved") or last_status in ("Delivered",) or (not is_chronic)
            out.append(dict(diagnosis=g.diagnosis.iloc[0], code=code, category=cat, chronic=is_chronic, first_recorded=g.visit_date.iloc[0],
                            onset=g.disease_onset_date.iloc[0], last_recorded=g.visit_date.iloc[-1], encounters=int(len(g)), episodes=max(1, episodes),
                            latest_status=last_status, currently_active=bool(is_chronic and not resolved and b["patient"]["patient_status"] != "Deceased")))
        return sorted(out, key=lambda x: x["first_recorded"])

    def lab_trend(self, b: dict, parameter: str) -> list[dict]:
        lab = b["lab_reports"]
        x = lab[lab.parameter == parameter].sort_values("test_date")
        return [dict(date=r.test_date, value=r.result_value, unit=r.unit, flag=r.abnormal_flag, interpretation=r.interpretation) for r in x.itertuples()]

    def medications(self, b: dict) -> dict:
        rx = b["medications"].sort_values("start_date")
        dn = self.doctor_names()

        def rows(df):
            return [dict(prescription_id=r.prescription_id, medication=f"{r.medication_name} {r.strength}", generic=r.generic_name, dosage=r.dosage,
                         frequency=r.frequency, start=r.start_date, end=r.end_date or None, reason=r.reason_for_prescription, status=r.medication_status,
                         status_reason=r.status_reason, prescribed_by=f"{r.prescribed_by_doctor_id} - {dn.get(r.prescribed_by_doctor_id, '')}") for r in df.itertuples()]
        return {"current": rows(rx[rx.medication_status == "Active"]),
                "discontinued_or_changed": rows(rx[rx.medication_status.isin(["Discontinued", "Changed"])]),
                "completed_courses": rows(rx[rx.medication_status == "Completed"])}

    def surgeries(self, b: dict) -> list[dict]:
        dn = self.doctor_names()
        s = b["surgeries"].sort_values("surgery_date")
        return [dict(surgery_id=r.surgery_id, date=r.surgery_date, name=r.surgery_name, reason=r.reason_for_surgery, priority=r.priority,
                     surgeon=f"{r.surgeon_id} - {dn.get(r.surgeon_id, '')}", anaesthesia=r.anesthesia_type,
                     anaesthesiologist=f"{r.anesthesiologist_id} - {dn.get(r.anesthesiologist_id, '')}" if r.anesthesiologist_id else "Not required (local/topical)",
                     theatre=r.operation_theatre_id, time=f"{r.start_time}-{r.end_time}", complications=r.complications, recovery=r.recovery_status,
                     admission_id=r.admission_id) for r in s.itertuples()]

    def admissions(self, b: dict) -> list[dict]:
        a = b["admissions"].sort_values("admission_date")
        return [dict(admission_id=r.admission_id, admitted=r.admission_date, discharged=r.discharge_date or "still admitted", type=r.admission_type,
                     reason=r.admission_reason, diagnosis=f"{r.diagnosis} ({r.diagnosis_code})", department=r.department, icu=r.icu_stay, icu_days=r.icu_days,
                     length_of_stay_days=r.length_of_stay_days, condition_on_admission=r.admission_condition, discharge_condition=r.discharge_condition,
                     status=r.admission_status, treatment=r.treatment_summary) for r in a.itertuples()]

    def visits(self, b: dict) -> list[dict]:
        mh = b["medical_history"].sort_values("visit_date")
        return [dict(date=r.visit_date, encounter_id=r.encounter_id, type=r.visit_type, department=r.department, diagnosis=f"{r.diagnosis} ({r.diagnosis_code})",
                     status=r.condition_status, doctor_id=r.doctor_id, complaint=r.chief_complaint) for r in mh.itertuples()]

    def journey_summary(self, b: dict) -> str:
        p = b["patient"]
        conds = self.conditions(b)
        mh = b["medical_history"]
        s = [f"{p['first_name']} {p['last_name']} ({p['user_id']}), {p['gender'].lower()}, born {p['date_of_birth']}, registered on {p['registration_date']}."]
        s.append(f"{len(mh)} hospital encounters between {mh.visit_date.min()} and {mh.visit_date.max()}, including {len(b['admissions'])} admission(s) "
                 f"and {len(b['surgeries'])} operation(s).")
        chron = [c for c in conds if c["chronic"]]
        if chron:
            s.append("Chronic conditions: " + "; ".join(f"{c['diagnosis']} (first recorded {c['first_recorded'][:4]}, {c['latest_status'].lower()})" for c in chron) + ".")
        acute = [c for c in conds if not c["chronic"]]
        if acute:
            s.append("Acute / episodic illnesses: " + "; ".join(f"{c['diagnosis']} ({c['first_recorded'][:4]}{', x' + str(c['episodes']) if c['episodes'] > 1 else ''})" for c in acute[:12]) + ".")
        for sg in self.surgeries(b):
            s.append(f"Underwent {sg['name']} on {sg['date']} ({sg['surgeon']}); complications: {sg['complications'].lower()}.")
        a1c = self.lab_trend(b, "HbA1c")
        if len(a1c) >= 2:
            s.append(f"HbA1c moved from {a1c[0]['value']}% ({a1c[0]['date'][:4]}) to {a1c[-1]['value']}% ({a1c[-1]['date'][:4]}).")
        if p["patient_status"] == "Deceased":
            mr = b["mortality_records"].iloc[0]
            s.append(f"Died on {mr.date_of_death} at age {mr.age_at_death}; recorded cause: {mr.primary_cause} ({mr.death_type.lower()}).")
        else:
            s.append(f"Current status: {p['patient_status']}.")
        return " ".join(s)

    def report(self, user_id: str) -> dict:
        b = self.patient(user_id)
        p = b["patient"]
        dn = self.doctor_names()
        conds = self.conditions(b)
        mh = b["medical_history"].sort_values("visit_date")
        last = mh.iloc[-1] if len(mh) else None
        obs = []
        for prm in KEY_LAB_PARAMS:
            tr = self.lab_trend(b, prm)
            if tr:
                obs.append(dict(parameter=prm, results=tr))
        abnormal_latest = []
        lab = b["lab_reports"].sort_values("test_date")
        for (code, prm), g in lab.groupby(["test_code", "parameter"]):
            r = g.iloc[-1]
            if r.abnormal_flag not in ("N",):
                abnormal_latest.append(f"{prm}: {r.result_value} {r.unit} ({r.interpretation}) on {r.test_date}")
        return {
            "report_type": "Synthetic patient medical record summary (for chatbot testing; not real patient data)",
            "1_basic_information": {k: p[k] for k in ["user_id", "first_name", "last_name", "gender", "date_of_birth", "age", "blood_group", "marital_status",
                                                      "occupation", "city", "state", "preferred_language", "phone_number", "email", "emergency_contact"]},
            "2_registration": {"registration_date": p["registration_date"], "primary_doctor": f"{p['primary_doctor_id']} - {dn.get(p['primary_doctor_id'], '')}",
                               "insurance_provider": p["insurance_provider"], "insurance_policy_id": p["insurance_policy_id"], "household_id": p["household_id"],
                               "registered_family_members": [f"{r.related_user_id} ({r.relationship})" for r in b["patient_relationships"].itertuples()]},
            "3_previous_medical_history": [f"{c['diagnosis']} ({c['code']}) - first recorded {c['first_recorded']}" for c in conds],
            "4_hospital_visits": self.visits(b),
            "5_diagnosed_diseases": conds,
            "6_chronic_conditions": [c for c in conds if c["chronic"]],
            "7_medications": self.medications(b),
            "8_allergies": [f"{r.allergen} ({r.allergy_type}) - {r.reaction}, {r.severity}, diagnosed {r.diagnosis_date}, {r.current_status}" for r in b["patient_allergies"].itertuples()] or ["No known allergies"],
            "9_surgeries": self.surgeries(b),
            "10_admissions": self.admissions(b),
            "11_laboratory_history": {"key_trends": obs, "latest_abnormal_results": abnormal_latest, "total_lab_rows": int(len(lab))},
            "12_imaging": [f"{r.study_date}: {r.study_name} - {r.impression}" for r in b["imaging_reports"].sort_values("study_date").itertuples()],
            "13_family_history": [f"{r.relationship}: {r.condition}" + (f" (age {r.age_at_diagnosis})" if r.age_at_diagnosis else "") + f" - {r.notes}" for r in b["family_history"].itertuples()] or ["No significant family history reported"],
            "14_clinical_observations": {"latest_vitals": (b["vital_signs"].sort_values("recorded_at").iloc[-1][["recorded_at", "blood_pressure", "heart_rate", "temperature_c", "oxygen_saturation", "weight_kg", "bmi"]].to_dict() if len(b["vital_signs"]) else None),
                                         "procedures": [f"{r.procedure_date}: {r.procedure_name}" for r in b["patient_procedures"].sort_values("procedure_date").itertuples()][-15:],
                                         "vaccinations": [f"{r.vaccination_date}: {r.vaccine_name} {r.dose} ({r.source})" for r in b["vaccination_records"].sort_values("vaccination_date").itertuples()],
                                         "referrals": [f"{r.referral_date}: {r.from_department} -> {r.to_department} ({r.referral_status})" for r in b["referrals"].itertuples()]},
            "15_current_status": {"patient_status": p["patient_status"], "last_visit": dict(date=last.visit_date, type=last.visit_type, diagnosis=last.diagnosis, status=last.condition_status) if last is not None else None,
                                  "currently_active_conditions": [c["diagnosis"] for c in conds if c["currently_active"]]},
            "16_death_information": (b["mortality_records"].iloc[0].to_dict() if len(b["mortality_records"]) else None),
            "17_journey_summary": self.journey_summary(b),
        }


def to_text(r: dict) -> str:
    """LLM-friendly plain-text rendering of report()."""
    L = [f"# Patient report - {r['1_basic_information']['user_id']}", r["report_type"], ""]
    bi = r["1_basic_information"]
    L += ["## 1. Basic information", f"{bi['first_name']} {bi['last_name']}, {bi['gender']}, DOB {bi['date_of_birth']} (age {bi['age']}), blood group {bi['blood_group']}, "
          f"{bi['marital_status']}, {bi['occupation']}, {bi['city']}, {bi['state']}. Preferred language: {bi['preferred_language']}. Emergency contact: {bi['emergency_contact']}.", ""]
    rg = r["2_registration"]
    L += ["## 2. Registration", f"Registered {rg['registration_date']}; primary doctor {rg['primary_doctor']}; insurance: {rg['insurance_provider']} {rg['insurance_policy_id']}."
          + (f" Registered family members: {', '.join(rg['registered_family_members'])}." if rg["registered_family_members"] else ""), ""]
    L += ["## 3. Previous medical history"] + [f"- {x}" for x in r["3_previous_medical_history"]] + [""]
    L += ["## 4. Hospital visits (chronological)"] + [f"- {v['date']} | {v['type']} | {v['department']} | {v['diagnosis']} | {v['status']} | {v['encounter_id']}" for v in r["4_hospital_visits"]] + [""]
    L += ["## 5. Diagnosed diseases"] + [f"- {c['diagnosis']} ({c['code']}): first {c['first_recorded']}, last {c['last_recorded']}, {c['encounters']} encounter(s), "
                                         f"{c['episodes']} episode(s), latest status: {c['latest_status']}" for c in r["5_diagnosed_diseases"]] + [""]
    L += ["## 6. Chronic conditions"] + ([f"- {c['diagnosis']} (since {c['onset'] or c['first_recorded']}) - {'ACTIVE' if c['currently_active'] else c['latest_status']}" for c in r["6_chronic_conditions"]] or ["- None"]) + [""]
    m = r["7_medications"]
    L += ["## 7. Medications", "Current:"] + ([f"- {x['medication']} {x['frequency']} for {x['reason']} (since {x['start']}, by {x['prescribed_by']})" for x in m["current"]] or ["- None"])
    L += ["Discontinued / changed:"] + ([f"- {x['medication']} ({x['start']} to {x['end']}): {x['status']} - {x['status_reason']}" for x in m["discontinued_or_changed"]] or ["- None"])
    L += [f"Completed short courses: {len(m['completed_courses'])} (e.g. " + "; ".join(f"{x['medication']} {x['start']}" for x in m["completed_courses"][-5:]) + ")", ""]
    L += ["## 8. Allergies"] + [f"- {x}" for x in r["8_allergies"]] + [""]
    L += ["## 9. Surgeries"] + ([f"- {s['date']}: {s['name']} for {s['reason']}; surgeon {s['surgeon']}; {s['anaesthesia']}; theatre {s['theatre']} {s['time']}; complications: {s['complications']}; {s['recovery']}" for s in r["9_surgeries"]] or ["- None"]) + [""]
    L += ["## 10. Admissions"] + ([f"- {a['admitted']} to {a['discharged']}: {a['diagnosis']} ({a['type']}, {a['department']}); ICU: {a['icu']}; discharge: {a['discharge_condition']} [{a['status']}]" for a in r["10_admissions"]] or ["- None"]) + [""]
    L += ["## 11. Laboratory history"]
    for t in r["11_laboratory_history"]["key_trends"]:
        L.append(f"- {t['parameter']}: " + ", ".join(f"{x['date']} {x['value']}{(' ' + x['unit']) if x['unit'] else ''} ({x['flag']})" for x in t["results"][-12:]))
    L += ["Latest abnormal results:"] + [f"- {x}" for x in r["11_laboratory_history"]["latest_abnormal_results"][:20]] + [""]
    L += ["## 12. Imaging"] + ([f"- {x}" for x in r["12_imaging"]] or ["- None"]) + [""]
    L += ["## 13. Family history"] + [f"- {x}" for x in r["13_family_history"]] + [""]
    co = r["14_clinical_observations"]
    L += ["## 14. Clinical observations", f"Latest vitals: {co['latest_vitals']}"] + [f"- Procedure {x}" for x in co["procedures"]] + [f"- Vaccine {x}" for x in co["vaccinations"][-10:]] + [f"- Referral {x}" for x in co["referrals"]] + [""]
    cs = r["15_current_status"]
    L += ["## 15. Current status", f"{cs['patient_status']}. Last visit: {cs['last_visit']}. Active conditions: {', '.join(cs['currently_active_conditions']) or 'none'}.", ""]
    if r["16_death_information"]:
        d = r["16_death_information"]
        L += ["## 16. Death information", f"Died {d['date_of_death']} aged {d['age_at_death']}. Primary cause: {d['primary_cause']}. Contributing: {d['contributing_conditions']}. "
              f"Place: {d['place_of_death']} ({d['death_type']}). {d['death_summary']}", ""]
    L += ["## 17. Summary of medical journey", r["17_journey_summary"]]
    return "\n".join(L)
