"""metadata/dataset_summary.json, metadata/data_dictionary.json, metadata/generation_config.json."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from . import config
from .util import write_json

FILES = {
    "patient_index.csv": "One row per synthetic patient (10,000). Master demographic and registration record; user_id is the key used by every other file.",
    "medical_history.csv": "One row per hospital encounter (OPD, follow-up, emergency, admission, vaccination...). Holds the encounter's diagnosis, vitals, history snapshot and plan.",
    "diagnoses.csv": "Reference catalog of diseases with WHO ICD-10 codes used in medical_history.csv.",
    "lab_reports.csv": "Laboratory results, one row per reported parameter; report_id groups parameters of one ordered test.",
    "medications.csv": "Prescription history linked to the prescribing encounter; status shows Active / Completed / Discontinued / Changed.",
    "admissions.csv": "Inpatient admissions (one per admitting encounter) with ward/ICU stay and discharge outcome.",
    "discharge_summaries.json": "Narrative discharge summary for every completed admission.",
    "surgeries.csv": "Operations performed, linked to admission, surgeon, anaesthesiologist and theatre slot.",
    "doctors.csv": "Synthetic doctors with department, fees, weekly consultation and operation timings, and employment dates.",
    "staff.csv": "Nurses, technicians, pharmacists, front-office and administrative staff.",
    "hospital_policies.json": "Synthetic hospital information, rules, fee schedule, OT allocation and translations (Hindi, Marathi, Tamil).",
    "operation_schedule.csv": "Operation-theatre timetable: completed (historical), rescheduled, cancelled, future scheduled bookings and reserved emergency slots.",
    "patient_allergies.csv": "Documented allergies with reaction, severity and status.",
    "family_history.csv": "Family medical history; rows referencing registered relatives cite their patient ID.",
    "mortality_records.csv": "One record per deceased patient with cause, contributing conditions and place of death.",
    "vital_signs.csv": "Vital signs per encounter plus daily inpatient observations.",
    "imaging_reports.csv": "X-ray, ultrasound, CT, MRI, echo, mammography and DEXA reports.",
    "referrals.csv": "Referrals between departments/doctors with the resulting appointment encounter.",
    "insurance_claims.csv": "Insurance claims for insured inpatient admissions (Approved / Partially Approved / Rejected / Pending).",
    "billing_records.csv": "One invoice per encounter with itemised charges, discounts, insurance cover, payments and balance.",
    "patient_procedures.csv": "Non-surgical procedures (ECG, dialysis, chemotherapy, endoscopy, physiotherapy, transfusion...).",
    "vaccination_records.csv": "Immunisations given at the hospital plus externally documented childhood doses.",
    "clinical_notes.json": "SOAP-style clinical notes for key encounters, including the patient's own words in their language (Hindi, Hinglish, Marathi, Tamil, Bengali, Telugu or English) with English translation.",
    "patient_relationships.csv": "Family links between registered patients (spouse, parent, child, sibling, grandparent).",
    "chatbot_test_queries.json": "Evaluation questions with expected answers computed from the files.",
}
COLUMN_NOTES = {
    "user_id": "Patient identifier PAT000001-PAT010000 (issued in registration order).",
    "encounter_id": "Encounter identifier (ENC########) from medical_history.csv.",
    "age": "patient_index: age in completed years on 2026-11-25 for living patients; age at death for deceased patients.",
    "age_at_visit": "Age in years (decimal) on the visit date.",
    "patient_status": "Active (seen within 3 years), Inactive (no visit for > 3 years) or Deceased.",
    "registration_date": "Date of the first hospital encounter.",
    "preferred_language": "Language the patient prefers; drives the language of patient statements in clinical_notes.json.",
    "household_id": "Family household shared by related registered patients (blank for unlinked patients).",
    "visit_type": "OPD, Follow-up, Teleconsultation, Emergency, Emergency/Elective/Maternity Admission, Day Care, Routine Checkup, Antenatal Visit, Vaccination, etc.",
    "diagnosis_code": "WHO ICD-10 code; must exist in diagnoses.csv.",
    "condition_status": "Status of the condition at this encounter (Newly diagnosed, Controlled, Uncontrolled, Resolved, Fatal...).",
    "disease_onset_date": "Onset of the condition (for chronic disease the original onset, possibly before registration).",
    "pre_existing_condition": "Active chronic conditions recorded before this encounter.",
    "previous_medical_history": "Earlier diagnoses at this hospital (most recent 6, with year).",
    "family_medical_history": "Family history known at the time of the encounter.",
    "admission_id": "Admission created by this encounter (blank for outpatient encounters).",
    "abnormal_flag": "N normal, H high, L low, HH critical high, LL critical low, B borderline, A abnormal (qualitative).",
    "report_status": "Final, Amended or Preliminary.",
    "medication_status": "Active, Completed (course finished), Discontinued or Changed (dose/drug switched); see status_reason.",
    "schedule_status": "Completed, Rescheduled, Cancelled, Scheduled (future) or Emergency Slot (Reserved).",
    "record_type": "Historical (on or before 2026-11-25) or Future (bookings after the reference date).",
    "death_type": "In-hospital death, Brought dead to Emergency Department, or Reported (out-of-hospital) death.",
    "result_value": "Numeric value or qualitative result; values are simulated and simplified.",
}


def build(directory: Path | None = None):
    d = Path(directory or config.OUT_DIR)
    meta = d / "metadata"
    meta.mkdir(parents=True, exist_ok=True)
    # data dictionary
    dd = {}
    for f, desc in FILES.items():
        p = d / f
        if not p.exists():
            continue
        entry = {"description": desc, "format": f.rsplit(".", 1)[1].upper()}
        if f.endswith(".csv"):
            cols = pd.read_csv(p, nrows=5, dtype=str).columns.tolist()
            entry["columns"] = {c: COLUMN_NOTES.get(c, c.replace("_", " ").capitalize() + ".") for c in cols}
            entry["primary_key"] = cols[0]
        dd[f] = entry
    dd["_relationships"] = [
        "patient_index.user_id 1-N medical_history.user_id", "medical_history.encounter_id 1-N lab_reports / medications / vital_signs / imaging_reports / patient_procedures / billing_records / vaccination_records",
        "medical_history.encounter_id 1-0..1 admissions.encounter_id", "admissions.admission_id 1-0..N surgeries.admission_id", "surgeries.schedule_id 1-1 operation_schedule.schedule_id",
        "admissions.admission_id 1-0..1 discharge_summaries.admission_id / insurance_claims.admission_id", "billing_records.invoice_id 1-0..1 insurance_claims.invoice_id",
        "doctors.doctor_id referenced by medical_history.doctor_id, medications.prescribed_by_doctor_id, lab_reports.ordered_by_doctor_id, surgeries.surgeon_id/anesthesiologist_id, operation_schedule.doctor_id, patient_index.primary_doctor_id",
        "staff.staff_id referenced by vital_signs.recorded_by_staff_id, vaccination_records.administered_by_staff_id",
        "patient_index.user_id 1-0..1 mortality_records.user_id; mortality_records.hospitalization_id -> admissions.admission_id",
    ]
    write_json(dd, "data_dictionary.json", out_dir=meta, indent=2)
    write_json(config.as_dict(), "generation_config.json", out_dir=meta, indent=2)
    # summary
    pi = pd.read_csv(d / "patient_index.csv", dtype=str, keep_default_na=False)
    mh = pd.read_csv(d / "medical_history.csv", dtype=str, keep_default_na=False, usecols=["user_id", "visit_date", "visit_type", "diagnosis", "diagnosis_category", "department"])
    mr = pd.read_csv(d / "mortality_records.csv", dtype=str, keep_default_na=False)
    ages = pi.age.astype(int)
    vc = mh.groupby("user_id").size()
    sizes = {p.name: p.stat().st_size for p in sorted(d.iterdir()) if p.is_file() and p.suffix in (".csv", ".json")}
    rows = {}
    for p in sorted(d.glob("*.csv")):
        with open(p, encoding="utf-8") as fh:
            rows[p.name] = sum(1 for _ in fh) - 1
    for p in ("discharge_summaries.json", "clinical_notes.json"):
        rows[p] = len(json.loads((d / p).read_text(encoding="utf-8")))
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "seed": config.SEED,
        "history_window": [config.HISTORY_START.isoformat(), config.REFERENCE_DATE.isoformat()],
        "record_counts": rows, "file_sizes_bytes": sizes, "total_size_mb": round(sum(sizes.values()) / 1e6, 1),
        "patients": {"total": len(pi), "status": pi.patient_status.value_counts().to_dict(), "gender": pi.gender.value_counts().to_dict(),
                     "age_groups_living_or_at_death": pd.cut(ages, [-1, 0, 12, 19, 39, 59, 79, 120], labels=["<1", "1-12", "13-19", "20-39", "40-59", "60-79", "80+"]).value_counts().sort_index().to_dict(),
                     "born_by_decade": pd.to_datetime(pi.date_of_birth).dt.year.floordiv(10).mul(10).value_counts().sort_index().to_dict(),
                     "preferred_language": pi.preferred_language.value_counts().to_dict(), "top_cities": pi.city.value_counts().head(10).to_dict(),
                     "blood_group": pi.blood_group.value_counts().to_dict(), "insurance": pi.insurance_provider.value_counts().to_dict()},
        "visits_per_patient": {"mean": round(vc.mean(), 1), "median": float(vc.median()), "max": int(vc.max()),
                               "distribution": {k: int(v) for k, v in pd.cut(vc, [0, 1, 5, 10, 20, 50, 1000], labels=["1", "2-5", "6-10", "11-20", "21-50", "51+"]).value_counts().sort_index().items()}},
        "encounters_by_year": pd.to_datetime(mh.visit_date).dt.year.value_counts().sort_index().to_dict(),
        "visit_types": mh.visit_type.value_counts().to_dict(),
        "top_diagnoses": mh[mh.diagnosis_category != "Preventive"].diagnosis.value_counts().head(25).to_dict(),
        "diagnosis_categories": mh.diagnosis_category.value_counts().to_dict(),
        "mortality": {"deaths": len(mr), "by_type": mr.death_type.value_counts().to_dict(), "by_year": pd.to_datetime(mr.date_of_death).dt.year.value_counts().sort_index().to_dict(),
                      "top_causes": mr.primary_cause.value_counts().head(12).to_dict()},
        "notes": "All data is synthetic. Clinical values are simulated and simplified; not a clinically validated reference.",
    }
    write_json(json.loads(json.dumps(summary, default=str)), "dataset_summary.json", out_dir=meta, indent=2)
    return summary
