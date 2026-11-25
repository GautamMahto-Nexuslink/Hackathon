"""Dataset validator: referential integrity, chronology, ages, schedules, codes and medication safety.

Usage: python -m scripts.hospital.validate_dataset [--dir data/knowledge]
Writes <dir>/metadata/validation_report.json and exits non-zero if critical errors exist.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from . import config

ICD_RE = re.compile(r"^[A-Z][0-9]{2}(\.[0-9A-Z]{1,4})?$")


class Report:
    def __init__(self):
        self.errors = defaultdict(list)
        self.warnings = defaultdict(list)

    def err(self, check: str, n: int, examples):
        if n:
            self.errors[check] = [int(n), [str(x) for x in list(examples)[:8]]]

    def warn(self, check: str, n: int, examples):
        if n:
            self.warnings[check] = [int(n), [str(x) for x in list(examples)[:8]]]


def _load(d: Path):
    def rd(name, **kw):
        return pd.read_csv(d / name, dtype=str, keep_default_na=False, **kw)
    t = {n[:-4]: rd(n) for n in [
        "patient_index.csv", "medical_history.csv", "diagnoses.csv", "lab_reports.csv", "medications.csv", "admissions.csv", "surgeries.csv",
        "doctors.csv", "staff.csv", "operation_schedule.csv", "patient_allergies.csv", "family_history.csv", "mortality_records.csv",
        "vital_signs.csv", "imaging_reports.csv", "referrals.csv", "insurance_claims.csv", "billing_records.csv", "patient_procedures.csv",
        "vaccination_records.csv", "patient_relationships.csv"]}
    for j in ["discharge_summaries.json", "clinical_notes.json", "hospital_policies.json"]:
        t[j[:-5]] = json.loads((d / j).read_text(encoding="utf-8"))
    return t


def _dt(s):
    return pd.to_datetime(s, errors="coerce", format="%Y-%m-%d")


def validate(d: Path) -> dict:
    R = Report()
    t = _load(d)
    pi, mh, meds, labs, adm, srg, docs = t["patient_index"], t["medical_history"], t["medications"], t["lab_reports"], t["admissions"], t["surgeries"], t["doctors"]
    REF = pd.Timestamp(config.REFERENCE_DATE)

    # ---- patients
    n = len(pi)
    R.err("patient_count_not_10000", int(n != config.TOTAL_PATIENTS), [f"found {n}"])
    dup = pi[pi.user_id.duplicated()].user_id
    R.err("duplicate_patient_ids", len(dup), dup)
    R.err("invalid_patient_id_format", (~pi.user_id.str.match(r"^PAT\d{6}$")).sum(), pi.user_id[~pi.user_id.str.match(r"^PAT\d{6}$")])
    mand = {"patient_index": ["user_id", "first_name", "last_name", "age", "date_of_birth", "gender", "blood_group", "registration_date", "patient_status", "primary_doctor_id"],
            "medical_history": ["record_id", "user_id", "encounter_id", "visit_date", "visit_type", "department", "diagnosis", "diagnosis_code", "doctor_id", "encounter_status"],
            "medications": ["prescription_id", "user_id", "encounter_id", "medication_name", "start_date", "prescribed_by_doctor_id", "medication_status"],
            "lab_reports": ["lab_id", "user_id", "encounter_id", "test_date", "test_name", "parameter", "result_value"],
            "admissions": ["admission_id", "user_id", "encounter_id", "admission_date", "attending_doctor_id", "admission_status"],
            "surgeries": ["surgery_id", "user_id", "encounter_id", "surgery_date", "surgeon_id", "operation_theatre_id"]}
    for tbl, cols in mand.items():
        df = t[tbl]
        for c in cols:
            miss = df[df[c].str.strip() == ""]
            R.err(f"missing_mandatory:{tbl}.{c}", len(miss), miss.iloc[:, 0])
    dob, reg, dod = _dt(pi.date_of_birth), _dt(pi.registration_date), _dt(pi.deceased_date)
    R.err("invalid_dates:patient_index", dob.isna().sum() + reg.isna().sum(), pi.user_id[dob.isna() | reg.isna()])
    R.err("registration_before_birth", (reg < dob).sum(), pi.user_id[reg < dob])
    R.err("registration_before_2006_or_after_reference", ((reg < pd.Timestamp(config.HISTORY_START)) | (reg > REF)).sum(), pi.user_id[(reg < pd.Timestamp(config.HISTORY_START)) | (reg > REF)])
    ref_for_age = dod.fillna(REF)
    exp_age = ref_for_age.dt.year - dob.dt.year - ((ref_for_age.dt.month * 100 + ref_for_age.dt.day) < (dob.dt.month * 100 + dob.dt.day)).astype(int)
    bad_age = pi[exp_age != pi.age.astype(int)]
    R.err("invalid_patient_age", len(bad_age), bad_age.user_id)
    dec = pi.patient_status == "Deceased"
    R.err("deceased_without_date", (dec & dod.isna()).sum(), pi.user_id[dec & dod.isna()])
    R.err("date_without_deceased_status", (~dec & dod.notna()).sum(), pi.user_id[~dec & dod.notna()])
    pids = set(pi.user_id)
    R.err("primary_doctor_not_found", (~pi.primary_doctor_id.isin(set(docs.doctor_id))).sum(), pi.user_id[~pi.primary_doctor_id.isin(set(docs.doctor_id))])
    no_enc = pids - set(mh.user_id)
    R.err("patients_without_any_encounter", len(no_enc), sorted(no_enc))

    # ---- encounters
    pmap = pi.set_index("user_id")
    m = mh.merge(pi[["user_id", "date_of_birth", "deceased_date", "registration_date"]], on="user_id", how="left")
    vd, mdob, mdod, mreg = _dt(m.visit_date), _dt(m.date_of_birth), _dt(m.deceased_date), _dt(m.registration_date)
    R.err("encounter_unknown_patient", m.date_of_birth.isna().sum(), m.encounter_id[m.date_of_birth == ""])
    R.err("invalid_dates:medical_history", vd.isna().sum(), m.encounter_id[vd.isna()])
    R.err("encounter_before_birth", (vd < mdob).sum(), m.encounter_id[vd < mdob])
    R.err("encounter_after_death", (vd > mdod).sum(), m.encounter_id[vd > mdod])
    R.err("encounter_before_registration", (vd < mreg).sum(), m.encounter_id[vd < mreg])
    R.err("encounter_after_reference_date", (vd > REF).sum(), m.encounter_id[vd > REF])
    R.err("duplicate_encounter_ids", mh.encounter_id.duplicated().sum(), mh.encounter_id[mh.encounter_id.duplicated()])
    age_calc = (vd - mdob).dt.days / 365.25
    bad = (age_calc - m.age_at_visit.astype(float)).abs() > 0.06
    R.err("incorrect_age_at_encounter", bad.sum(), m.encounter_id[bad])
    first = m.groupby("user_id").visit_date.min()
    mism = [u for u, fv in first.items() if fv != pmap.at[u, "registration_date"]]
    R.warn("registration_date_differs_from_first_visit", len(mism), mism)
    # diagnosis codes
    dx = t["diagnoses"]
    code_ok = set(dx["ICD-10_code"])
    name_by_code = dict(zip(dx["ICD-10_code"], dx["disease_name"]))
    R.err("invalid_icd10_format:diagnoses", (~dx["ICD-10_code"].str.match(ICD_RE)).sum(), dx["ICD-10_code"][~dx["ICD-10_code"].str.match(ICD_RE)])
    R.err("duplicate_icd10_in_catalog", dx["ICD-10_code"].duplicated().sum(), dx["ICD-10_code"][dx["ICD-10_code"].duplicated()])
    R.err("encounter_code_not_in_catalog", (~mh.diagnosis_code.isin(code_ok)).sum(), mh.encounter_id[~mh.diagnosis_code.isin(code_ok)])
    mism_name = mh[mh.diagnosis_code.map(name_by_code) != mh.diagnosis]
    R.err("diagnosis_name_code_mismatch", len(mism_name), mism_name.encounter_id)
    # doctors
    dids = set(docs.doctor_id)
    R.err("encounter_unknown_doctor", (~mh.doctor_id.isin(dids)).sum(), mh.encounter_id[~mh.doctor_id.isin(dids)])
    dj = docs.set_index("doctor_id")
    md = mh.merge(docs[["doctor_id", "joining_date", "exit_date", "department"]], on="doctor_id", how="left", suffixes=("", "_doc"))
    out_emp = (_dt(md.visit_date) < _dt(md.joining_date)) | ((md.exit_date != "") & (_dt(md.visit_date) > _dt(md.exit_date)))
    R.err("encounter_doctor_not_employed_on_date", out_emp.sum(), md.encounter_id[out_emp])
    enc_set = set(mh.encounter_id)
    enc_user = dict(zip(mh.encounter_id, mh.user_id))
    enc_date = dict(zip(mh.encounter_id, mh.visit_date))
    death = dict(zip(pi.user_id, pi.deceased_date))

    def fk(tbl, col="encounter_id", allow_blank=False):
        df = t[tbl]
        vals = df[col]
        bad = ~vals.isin(enc_set) & ~((vals == "") & allow_blank)
        R.err(f"{tbl}_references_missing_encounter", bad.sum(), df.iloc[:, 0][bad])
        wrong_user = df[vals.isin(enc_set) & (vals.map(enc_user) != df.user_id)]
        R.err(f"{tbl}_encounter_patient_mismatch", len(wrong_user), wrong_user.iloc[:, 0])

    for tbl in ["lab_reports", "medications", "admissions", "surgeries", "vital_signs", "imaging_reports", "patient_procedures", "billing_records"]:
        fk(tbl)
    fk("vaccination_records", allow_blank=True)
    for tbl, col in [("allergies", "patient_allergies"), ("family", "family_history"), ("mortality", "mortality_records"), ("rel", "patient_relationships"),
                     ("claims", "insurance_claims"), ("ref", "referrals")]:
        df = t[col]
        R.err(f"{col}_unknown_patient", (~df.user_id.isin(pids)).sum(), df.iloc[:, 0][~df.user_id.isin(pids)])
    rel = t["patient_relationships"]
    R.err("relationship_unknown_related_patient", (~rel.related_user_id.isin(pids)).sum(), rel.relationship_id[~rel.related_user_id.isin(pids)])

    # ---- records after death / before birth
    def after_death(tbl, date_col, label=None):
        df = t[tbl]
        dd = _dt(df.user_id.map(death))
        x = _dt(df[date_col])
        bad = x > dd
        R.err(f"{label or tbl}_after_death", bad.sum(), df.iloc[:, 0][bad])

    after_death("medications", "start_date", "prescription_start")
    after_death("medications", "end_date", "prescription_end")
    after_death("lab_reports", "test_date")
    after_death("surgeries", "surgery_date")
    after_death("imaging_reports", "study_date")
    after_death("patient_procedures", "procedure_date")
    after_death("vaccination_records", "vaccination_date")
    after_death("admissions", "discharge_date")
    vac = t["vaccination_records"]
    vb = _dt(vac.vaccination_date) < _dt(vac.user_id.map(dict(zip(pi.user_id, pi.date_of_birth))))
    R.err("vaccination_before_birth", vb.sum(), vac.vaccination_id[vb])

    # ---- prescriptions
    sd, ed = _dt(meds.start_date), _dt(meds.end_date)
    R.err("prescription_end_before_start", (ed < sd).sum(), meds.prescription_id[ed < sd])
    R.err("prescription_before_encounter", (sd < _dt(meds.encounter_id.map(enc_date))).sum(), meds.prescription_id[sd < _dt(meds.encounter_id.map(enc_date))])
    R.err("prescriber_unknown", (~meds.prescribed_by_doctor_id.isin(dids)).sum(), meds.prescription_id[~meds.prescribed_by_doctor_id.isin(dids)])
    ded = meds.user_id.map(death)
    act_dead = meds[(meds.medication_status == "Active") & (ded != "")]
    R.err("active_prescription_for_deceased_patient", len(act_dead), act_dead.prescription_id)
    _med_safety(R, t, meds, mh, pi)

    # ---- labs
    R.err("lab_date_before_encounter", (_dt(labs.test_date) < _dt(labs.encounter_id.map(enc_date))).sum(), labs.lab_id[_dt(labs.test_date) < _dt(labs.encounter_id.map(enc_date))])
    R.err("lab_unknown_ordering_doctor", (~labs.ordered_by_doctor_id.isin(dids)).sum(), labs.lab_id[~labs.ordered_by_doctor_id.isin(dids)])
    a1c = pd.to_numeric(labs.result_value[labs.parameter == "HbA1c"], errors="coerce")
    R.warn("implausible_hba1c", ((a1c < 3.5) | (a1c > 15)).sum(), labs.lab_id[labs.parameter == "HbA1c"][(a1c < 3.5) | (a1c > 15)])
    flags = labs.abnormal_flag.value_counts().to_dict()

    # ---- admissions
    ad, dd = _dt(adm.admission_date), _dt(adm.discharge_date)
    R.err("discharge_before_admission", (dd < ad).sum(), adm.admission_id[dd < ad])
    R.err("admission_date_differs_from_encounter", (adm.admission_date != adm.encounter_id.map(enc_date)).sum(), adm.admission_id[adm.admission_date != adm.encounter_id.map(enc_date)])
    still = adm[(adm.discharge_date == "") & (adm.admission_status != "Admitted (ongoing)")]
    R.err("missing_discharge_date", len(still), still.admission_id)
    los = (dd - ad).dt.days
    R.err("length_of_stay_mismatch", ((los != pd.to_numeric(adm.length_of_stay_days)) & dd.notna()).sum(), adm.admission_id[(los != pd.to_numeric(adm.length_of_stay_days)) & dd.notna()])
    overl = []
    for u, g in adm.assign(a=ad, b=dd.fillna(REF)).sort_values("a").groupby("user_id"):
        prev_b = None
        for _, r in g.iterrows():
            if prev_b is not None and r.a <= prev_b:
                overl.append(r.admission_id)
            prev_b = r.b
    R.err("overlapping_admissions_same_patient", len(overl), overl)
    # encounters inside another admission
    inside = []
    adm_iv = defaultdict(list)
    for r in adm.itertuples():
        adm_iv[r.user_id].append((r.admission_date, r.discharge_date or str(config.REFERENCE_DATE), r.encounter_id))
    for r in mh.itertuples():
        for a, b, e in adm_iv.get(r.user_id, ()):
            if e != r.encounter_id and a <= r.visit_date <= b:
                inside.append(r.encounter_id)
                break
    R.err("encounter_during_other_admission", len(inside), inside)

    # ---- surgeries
    sdt = _dt(srg.surgery_date)
    sa = srg.merge(adm[["admission_id", "admission_date", "discharge_date"]], on="admission_id", how="left", suffixes=("", "_adm"))
    R.err("surgery_unknown_admission", sa.admission_date.isna().sum(), sa.surgery_id[sa.admission_date.isna()])
    out_adm = (_dt(sa.surgery_date) < _dt(sa.admission_date)) | (_dt(sa.surgery_date) > _dt(sa.discharge_date_adm))
    R.err("surgery_outside_admission", out_adm.sum(), sa.surgery_id[out_adm])
    R.err("surgery_unknown_surgeon", (~srg.surgeon_id.isin(dids)).sum(), srg.surgery_id[~srg.surgeon_id.isin(dids)])
    bad_an = (srg.anesthesiologist_id != "") & ~srg.anesthesiologist_id.isin(dids)
    R.err("surgery_unknown_anesthesiologist", bad_an.sum(), srg.surgery_id[bad_an])
    no_an = (srg.anesthesiologist_id == "") & ~srg.anesthesia_type.str.lower().str.contains("local|topical")
    R.err("general_or_spinal_anaesthesia_without_anesthesiologist", no_an.sum(), srg.surgery_id[no_an])
    sdoc = srg.merge(docs[["doctor_id", "joining_date", "exit_date", "operation_days"]], left_on="surgeon_id", right_on="doctor_id", how="left")
    emp = (_dt(sdoc.surgery_date) < _dt(sdoc.joining_date)) | ((sdoc.exit_date != "") & (_dt(sdoc.surgery_date) > _dt(sdoc.exit_date)))
    R.err("surgeon_not_employed_on_date", emp.sum(), sdoc.surgery_id[emp])
    wd = _dt(sdoc.surgery_date).dt.strftime("%a")
    off = (sdoc.priority == "Elective") & ~pd.Series([w in o for w, o in zip(wd, sdoc.operation_days)])
    R.err("elective_surgery_not_on_surgeon_operating_day", off.sum(), sdoc.surgery_id[off])

    # ---- operation schedule conflicts
    os_ = t["operation_schedule"]
    R.err("schedule_unknown_doctor", (~os_.doctor_id.isin(dids)).sum(), os_.schedule_id[~os_.doctor_id.isin(dids)])

    def mins(s):
        h, mm = s.split(":")
        return int(h) * 60 + int(mm)

    conf_doc, conf_ot = [], []
    busy_d, busy_t = defaultdict(list), defaultdict(list)
    for r in os_.itertuples():
        s, e = mins(r.operation_start_time), mins(r.operation_end_time)
        for key, store, out in (((r.doctor_id, r.operation_date), busy_d, conf_doc), ((r.operation_theatre_id, r.operation_date), busy_t, conf_ot)):
            if any(not (e <= a or s >= b) for a, b in store[key]):
                out.append(r.schedule_id)
            store[key].append((s, e))
        if r.anesthesiologist_id:
            k = (r.anesthesiologist_id, r.operation_date)
            if any(not (e <= a or s >= b) for a, b in busy_d[k]):
                conf_doc.append(r.schedule_id)
            busy_d[k].append((s, e))
    R.err("conflicting_doctor_schedule", len(conf_doc), conf_doc)
    R.err("conflicting_operation_theatre_schedule", len(conf_ot), conf_ot)
    fut = os_[(os_.record_type == "Future") & (_dt(os_.operation_date) <= REF)]
    R.err("future_schedule_dated_in_past", len(fut), fut.schedule_id)
    hist = os_[(os_.record_type == "Historical") & (_dt(os_.operation_date) > REF)]
    R.err("historical_schedule_dated_in_future", len(hist), hist.schedule_id)
    comp = os_[os_.schedule_status == "Completed"]
    R.err("completed_schedule_without_surgery", (~comp.surgery_id.isin(set(srg.surgery_id))).sum(), comp.schedule_id[~comp.surgery_id.isin(set(srg.surgery_id))])
    leave = set(docs.doctor_id[docs.doctor_status == "On Leave"]) | set(docs.doctor_id[docs.doctor_status.isin(["Retired", "Resigned"])])
    fl = os_[(os_.record_type == "Future") & os_.doctor_id.isin(leave)]
    R.err("future_operation_assigned_to_unavailable_doctor", len(fl), fl.schedule_id)

    # ---- mortality
    mr = t["mortality_records"]
    R.err("deceased_without_mortality_record", len(set(pi.user_id[dec]) - set(mr.user_id)), sorted(set(pi.user_id[dec]) - set(mr.user_id)))
    R.err("mortality_record_for_living_patient", len(set(mr.user_id) - set(pi.user_id[dec])), sorted(set(mr.user_id) - set(pi.user_id[dec])))
    mm = mr.merge(pi[["user_id", "date_of_birth", "deceased_date"]], on="user_id", how="left")
    R.err("death_date_mismatch", (mm.date_of_death != mm.deceased_date).sum(), mm.mortality_id[mm.date_of_death != mm.deceased_date])
    dd2, db2 = _dt(mm.date_of_death), _dt(mm.date_of_birth)
    exp = dd2.dt.year - db2.dt.year - ((dd2.dt.month * 100 + dd2.dt.day) < (db2.dt.month * 100 + db2.dt.day)).astype(int)
    R.err("age_at_death_mismatch", (exp != mm.age_at_death.astype(int)).sum(), mm.mortality_id[exp != mm.age_at_death.astype(int)])
    hosp = mr[mr.hospitalization_id != ""]
    R.err("mortality_unknown_hospitalization", (~hosp.hospitalization_id.isin(set(adm.admission_id))).sum(), hosp.mortality_id[~hosp.hospitalization_id.isin(set(adm.admission_id))])
    ih = mr[mr.death_type == "In-hospital death"]
    R.err("in_hospital_death_without_admission", (ih.hospitalization_id == "").sum(), ih.mortality_id[ih.hospitalization_id == ""])

    # ---- billing / claims / referrals / staff
    bills, claims = t["billing_records"], t["insurance_claims"]
    R.err("claim_unknown_invoice", (~claims.invoice_id.isin(set(bills.invoice_id))).sum(), claims.claim_id[~claims.invoice_id.isin(set(bills.invoice_id))])
    R.err("claim_unknown_admission", (~claims.admission_id.isin(set(adm.admission_id))).sum(), claims.claim_id[~claims.admission_id.isin(set(adm.admission_id))])
    gross = pd.to_numeric(bills.gross_amount)
    neg = pd.to_numeric(bills.outstanding_balance) < 0
    R.err("negative_outstanding_balance", neg.sum(), bills.invoice_id[neg])
    parts = bills[["consultation_charges", "lab_charges", "imaging_charges", "procedure_charges", "pharmacy_charges", "room_charges", "icu_charges",
                   "surgery_charges", "ot_charges", "anesthesia_charges", "vaccination_charges", "other_charges"]].apply(pd.to_numeric).sum(axis=1)
    R.err("invoice_total_mismatch", (parts != gross).sum(), bills.invoice_id[parts != gross])
    ref = t["referrals"]
    badref = (ref.appointment_encounter_id != "") & ~ref.appointment_encounter_id.isin(enc_set)
    R.err("referral_unknown_appointment_encounter", badref.sum(), ref.referral_id[badref])
    sids = set(t["staff"].staff_id)
    for tbl, col in [("vital_signs", "recorded_by_staff_id"), ("vaccination_records", "administered_by_staff_id")]:
        df = t[tbl]
        bad = (df[col] != "") & ~df[col].isin(sids)
        R.err(f"{tbl}_unknown_staff", bad.sum(), df.iloc[:, 0][bad])

    # ---- JSON files
    ds = t["discharge_summaries"]
    adm_ids = set(adm.admission_id)
    R.err("discharge_summary_unknown_admission", sum(1 for x in ds if x["admission_id"] not in adm_ids), [x["discharge_summary_id"] for x in ds if x["admission_id"] not in adm_ids])
    notes = t["clinical_notes"]
    R.err("clinical_note_unknown_encounter", sum(1 for x in notes if x["encounter_id"] not in enc_set), [x["note_id"] for x in notes if x["encounter_id"] not in enc_set])

    # ---- distribution warnings (not errors)
    vc = mh.groupby("user_id").size()
    if (vc == vc.iloc[0]).all():
        R.warn("all_patients_same_visit_count", 1, [])
    healthy_only = (mh.groupby("user_id").diagnosis_category.apply(lambda s: set(s) <= {"Preventive"})).sum()

    counts = {
        "total_patients": int(n), "total_encounters": int(len(mh)), "total_diagnoses_in_catalog": int(len(dx)),
        "total_diagnosis_records": int(len(mh[mh.diagnosis_category != "Preventive"])), "distinct_diagnoses_used": int(mh.diagnosis_code.nunique()),
        "total_lab_report_rows": int(len(labs)), "total_lab_reports": int(labs.report_id.nunique()), "total_prescriptions": int(len(meds)),
        "total_admissions": int(len(adm)), "total_surgeries": int(len(srg)), "total_deceased_patients": int(dec.sum()),
        "total_active_patients": int((pi.patient_status == "Active").sum()), "total_inactive_patients": int((pi.patient_status == "Inactive").sum()),
        "total_doctors": int(len(docs)), "total_staff": int(len(t["staff"])), "total_operation_schedule_entries": int(len(os_)),
        "total_discharge_summaries": len(ds), "total_clinical_notes": len(notes), "patients_with_only_preventive_visits": int(healthy_only),
        "lab_flag_distribution": flags,
    }
    total_err = sum(v[0] for v in R.errors.values())
    total_warn = sum(v[0] for v in R.warnings.values())
    return {"dataset_directory": str(d), "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "reference_date": config.REFERENCE_DATE.isoformat(), **counts, "total_validation_errors": int(total_err), "total_warnings": int(total_warn),
            "errors": dict(R.errors), "warnings": dict(R.warnings), "passed": total_err == 0,
            "checks_run": ["unique patient ids", "patient count", "mandatory values", "date validity", "ages (index and per encounter)",
                           "encounters vs patients/birth/death/registration", "prescriptions/labs/vitals/imaging/procedures/bills -> encounters",
                           "surgeries -> patients/doctors/admissions", "mortality consistency", "records after death", "doctor employment dates",
                           "doctor and theatre schedule overlaps", "ICD-10 format and catalog membership", "admission/discharge chronology",
                           "overlapping admissions", "medication safety rules", "invoice arithmetic", "claims -> invoices/admissions", "JSON references"]}


def _med_safety(R: Report, t, meds, mh, pi):
    """Contraindication checks on concurrently active prescriptions."""
    from .catalog_drugs import DRUGS
    name_cls = {}
    for k, d in DRUGS.items():
        name_cls.setdefault((d["name"]), set()).update(d["cls"])
    m = meds.copy()
    m["cls"] = m.medication_name.map(lambda n: name_cls.get(n, set()))
    m["s"] = _dt(m.start_date)
    m["e"] = _dt(m.end_date).fillna(pd.Timestamp(config.REFERENCE_DATE))
    asthma = mh[mh.diagnosis_code.isin(["J45.9", "J46"])].groupby("user_id").visit_date.min()
    ckd45 = mh[mh.diagnosis_code.isin(["N18.4", "N18.5"])].groupby("user_id").visit_date.min()
    allergy = t["patient_allergies"]
    issues = defaultdict(list)
    for u, g in m.groupby("user_id"):
        rows = list(g.itertuples())
        a_date = asthma.get(u)
        c_date = ckd45.get(u)
        for r in rows:
            if "beta_blocker" in r.cls and a_date and r.e >= pd.Timestamp(a_date) and r.s >= pd.Timestamp(a_date):
                issues["beta_blocker_prescribed_to_asthmatic"].append(r.prescription_id)
            if "metformin" in r.cls and c_date and r.s >= pd.Timestamp(c_date):
                issues["metformin_started_in_ckd_stage4_5"].append(r.prescription_id)
            if "nsaid" in r.cls and c_date and r.s >= pd.Timestamp(c_date):
                issues["nsaid_in_advanced_ckd"].append(r.prescription_id)
        for i, a in enumerate(rows):
            for b in rows[i + 1:]:
                if a.s < b.e and b.s < a.e:
                    pair = a.cls | b.cls
                    if ("acei" in a.cls and "arb" in b.cls) or ("arb" in a.cls and "acei" in b.cls):
                        issues["acei_with_arb_concurrently"].append(f"{a.prescription_id}+{b.prescription_id}")
                    if ("anticoagulant" in a.cls and ("nsaid" in b.cls or "aspirin" in b.cls)) or ("anticoagulant" in b.cls and ("nsaid" in a.cls or "aspirin" in a.cls)):
                        issues["anticoagulant_with_nsaid_or_aspirin"].append(f"{a.prescription_id}+{b.prescription_id}")
    al = allergy.merge(m[["user_id", "prescription_id", "cls", "s"]], on="user_id")
    clsmap = {"Penicillin": "penicillin", "NSAIDs (ibuprofen, diclofenac)": "nsaid", "Aspirin": "aspirin"}
    al["acls"] = al.allergen.map(clsmap)
    viol = al[al.acls.notna() & (al.current_status == "Active") & (al.s >= _dt(al.diagnosis_date))]
    viol = viol[[ac in c for ac, c in zip(viol.acls, viol.cls)]]
    if len(viol):
        issues["drug_prescribed_despite_documented_allergy"] = list(viol.prescription_id)
    pmap = dict(zip(pi.user_id, zip(pi.gender, pi.date_of_birth)))
    for r in m[m.cls.map(lambda c: "valproate" in c)].itertuples():
        g, dob = pmap[r.user_id]
        age = (r.s - pd.Timestamp(dob)).days / 365.25
        if g == "Female" and 12 <= age <= 50:
            issues["valproate_in_woman_of_childbearing_age"].append(r.prescription_id)
    for k, v in issues.items():
        R.err(k, len(v), v)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(config.OUT_DIR))
    ap.add_argument("--patients", type=int, default=config.TOTAL_PATIENTS)
    a = ap.parse_args(argv)
    config.TOTAL_PATIENTS = a.patients
    d = Path(a.dir)
    rep = validate(d)
    (d / "metadata").mkdir(parents=True, exist_ok=True)
    (d / "metadata" / "validation_report.json").write_text(json.dumps(rep, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"errors: {rep['total_validation_errors']}  warnings: {rep['total_warnings']}  passed: {rep['passed']}")
    for k, (n, ex) in rep["errors"].items():
        print(f"  ERROR {k}: {n}  e.g. {ex[:3]}")
    for k, (n, ex) in rep["warnings"].items():
        print(f"  warn  {k}: {n}  e.g. {ex[:3]}")
    return 0 if rep["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
