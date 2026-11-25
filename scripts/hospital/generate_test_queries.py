"""chatbot_test_queries.json - questions with expected answers computed from the generated files."""
from __future__ import annotations

import json
from datetime import date, timedelta

import pandas as pd

from . import config
from .patient_records import Store
from .util import rng_for, write_json

Q: list[dict] = []


def add(cat, q, ans, pid=None, evidence=None, lang="English"):
    Q.append(dict(id=f"Q{len(Q) + 1:03d}", category=cat, language=lang, question=q, patient_id=pid, expected_answer=ans,
                  evidence=evidence or [], answer_source="Computed from data/knowledge files"))


def _list(xs, empty="None"):
    xs = list(dict.fromkeys(xs))
    return "; ".join(xs) if xs else empty


def pick_patients(s: Store) -> dict:
    mh, pi = s.t("medical_history"), s.t("patient_index")
    lab, srg, adm = s.t("lab_reports"), s.t("surgeries"), s.t("admissions")
    picks = {"first": "PAT000001"}
    a1c = lab[lab.parameter == "HbA1c"].groupby("user_id").size()
    alive = set(pi.user_id[pi.patient_status != "Deceased"])
    picks["diabetic"] = next(u for u in a1c.sort_values(ascending=False).index if u in alive)
    sc = srg.groupby("user_id").size()
    comp = set(srg.user_id[srg.complications != "None"])
    picks["surgical"] = next(u for u in sc.sort_values(ascending=False).index if u in comp) if comp else sc.idxmax()
    mr = s.t("mortality_records")
    picks["dead_hosp"] = mr[mr.death_type == "In-hospital death"].user_id.iloc[0]
    picks["dead_out"] = mr[mr.death_type != "In-hospital death"].user_id.iloc[0]
    ast = adm[adm.diagnosis_code == "J46"].groupby("user_id").size()
    picks["asthma"] = ast.idxmax() if len(ast) else adm.user_id.value_counts().index[0]
    vac = s.t("vaccination_records")
    kids = pi[(pi.age.astype(int) <= 6) & (pi.patient_status != "Deceased")].user_id
    vk = vac[vac.user_id.isin(kids) & (vac.source.str.startswith("Hospital"))].groupby("user_id").size()
    picks["child"] = vk.idxmax()
    only_prev = mh.groupby("user_id").diagnosis_category.apply(lambda x: set(x) <= {"Preventive"})
    cnt = mh.groupby("user_id").size()
    healthy = [u for u in only_prev[only_prev].index if cnt[u] >= 2]
    picks["healthy"] = healthy[0] if healthy else only_prev[only_prev].index[0]
    chronic_codes = s.chronic_codes()
    multi = mh[mh.diagnosis_code.isin(chronic_codes)].groupby("user_id").diagnosis_code.nunique()
    picks["multi"] = next(u for u in multi.sort_values(ascending=False).index if u in alive and u not in picks.values())
    icu = adm[adm.icu_stay == "Yes"].user_id
    picks["icu"] = next(u for u in icu if u in alive and u not in picks.values())
    return picks


def patient_questions(s: Store, key: str, pid: str):
    b = s.patient(pid)
    p = b["patient"]
    conds = s.conditions(b)
    mh = b["medical_history"].sort_values("visit_date")
    name = f"{p['first_name']} {p['last_name']}"
    chronic = [c for c in conds if c["chronic"]]
    meds = s.medications(b)
    sur = s.surgeries(b)
    adms = s.admissions(b)
    last = mh.iloc[-1]
    if key in ("first", "multi", "diabetic"):
        add("Patient History", f"What is the previous medical history of {pid}?",
            f"{name} ({pid}) has these recorded diagnoses: " + _list(f"{c['diagnosis']} (first recorded {c['first_recorded']})" for c in conds) + ".",
            pid, ["medical_history.csv"])
        add("Patient History", f"Which diseases has patient {pid} been diagnosed with?", _list(c["diagnosis"] for c in conds), pid, ["medical_history.csv"])
        add("Patient History", f"When was {pid} first registered at the hospital?", f"{p['registration_date']}", pid, ["patient_index.csv"])
        add("Patient History", f"How many times has {pid} visited the hospital?", f"{len(mh)} encounters (from {mh.visit_date.iloc[0]} to {last.visit_date}).", pid, ["medical_history.csv"])
        add("Patient History", f"What was {pid}'s last hospital visit?", f"{last.visit_date}: {last.visit_type} in {last.department} for {last.diagnosis} "
            f"(status: {last.condition_status}; encounter {last.encounter_id}).", pid, [last.encounter_id])
        add("Patient History", f"Does {pid} have any chronic diseases?",
            ("Yes: " + _list(f"{c['diagnosis']} (since {c['first_recorded'][:4]})" for c in chronic)) if chronic else "No chronic disease is recorded.", pid, ["medical_history.csv", "diagnoses.csv"])
        al = b["patient_allergies"]
        add("Patient History", f"Does {pid} have any known allergies?",
            ("Yes: " + _list(f"{r.allergen} ({r.reaction}, {r.severity.lower()}, {r.current_status})" for r in al.itertuples())) if len(al) else "No known allergies are recorded.",
            pid, ["patient_allergies.csv"])
        add("Diagnosis", f"Which conditions are currently active for {pid}?",
            _list([c["diagnosis"] for c in conds if c["currently_active"]], "No currently active chronic condition is recorded."), pid, ["medical_history.csv"])
        yrs = sorted({d[:4] for d in mh.visit_date})
        yr = yrs[len(yrs) // 2]
        dx_y = [c["diagnosis"] for c in conds if c["first_recorded"].startswith(yr)]
        add("Diagnosis", f"What diseases were newly diagnosed for {pid} during {yr}?", _list(dx_y, f"No new diagnosis was recorded in {yr}."), pid, ["medical_history.csv"])
        htn = [c for c in conds if c["code"] == "I10"]
        add("Diagnosis", f"Has {pid} ever been diagnosed with hypertension?",
            f"Yes - essential hypertension first recorded on {htn[0]['first_recorded']}." if htn else "No, hypertension is not recorded.", pid, ["medical_history.csv"])
        add("Treatment", f"What medications is {pid} currently taking?",
            _list([f"{m['medication']} ({m['frequency']}) for {m['reason']}" for m in meds["current"]], "No active medications are recorded."), pid, ["medications.csv"])
        add("Treatment", f"Has any medication been discontinued or changed for {pid}?",
            _list([f"{m['medication']} - {m['status']} on {m['end']}: {m['status_reason']}" for m in meds["discontinued_or_changed"]], "No."), pid, ["medications.csv"])
        prev = [m for m in meds["completed_courses"] + meds["discontinued_or_changed"]]
        add("Treatment", f"Which medications has {pid} taken previously?", _list([m["medication"].rsplit(" ", 2)[0] for m in prev][:25], "None"), pid, ["medications.csv"])
        if meds["current"]:
            m0 = meds["current"][0]
            add("Treatment", f"Which doctor prescribed {m0['medication']} to {pid}?", f"{m0['prescribed_by']} on {m0['start']} ({m0['prescription_id']}).", pid, [m0["prescription_id"]])
        add("Complex", f"Summarize the complete medical history of {pid}.", s.journey_summary(b), pid, ["patient_index.csv", "medical_history.csv", "surgeries.csv", "admissions.csv"])
        cut = str(config.REFERENCE_DATE.year - 10)
        recent = [c for c in conds if c["first_recorded"] >= cut]
        add("Complex", f"What were the major health changes for {pid} over the last 10 years?",
            _list([f"{c['first_recorded']}: {c['diagnosis']}" for c in recent], "No new diagnoses in the last 10 years.") + (f"; admissions: {len([a for a in adms if a['admitted'] >= cut])}"),
            pid, ["medical_history.csv", "admissions.csv"])
        rep = [c for c in conds if not c["chronic"] and c["episodes"] > 1]
        add("Complex", f"Which diseases were diagnosed more than once for {pid}?", _list([f"{c['diagnosis']} ({c['episodes']} episodes)" for c in rep], "None - no acute illness recurred."), pid, ["medical_history.csv"])
        ch = [m for m in meds["discontinued_or_changed"]]
        add("Complex", f"Did {pid}'s treatment change over time?",
            ("Yes: " + _list([f"{m['end']}: {m['medication']} {m['status'].lower()} ({m['status_reason']})" for m in ch])) if ch else "No recorded changes to long-term medication.",
            pid, ["medications.csv"])
    if key == "diabetic":
        tr = s.lab_trend(b, "HbA1c")
        by_year = {}
        for x in tr:
            by_year[x["date"][:4]] = x["value"]
        add("Complex", f"Compare {pid}'s HbA1c levels over different years.",
            "Latest HbA1c per year: " + ", ".join(f"{y}: {v}%" for y, v in by_year.items()) + f". First {tr[0]['value']}% on {tr[0]['date']}, latest {tr[-1]['value']}% on {tr[-1]['date']}.",
            pid, ["lab_reports.csv"])
        t2 = [c for c in conds if c["code"].startswith(("E10", "E11"))]
        add("Diagnosis", f"When was {pid} diagnosed with diabetes?",
            f"{t2[0]['diagnosis']} first recorded on {t2[0]['first_recorded']} (onset date {t2[0]['onset']})." if t2 else "No diabetes diagnosis recorded.", pid, ["medical_history.csv"])
        add("Complex", f"{pid} ka sugar control kaisa raha hai saalon mein?",
            "HbA1c trend: " + ", ".join(f"{x['date'][:4]}: {x['value']}%" for x in tr[-6:]) + ". (Answer in Hinglish/Hindi.)", pid, ["lab_reports.csv"], lang="Hinglish")
    if key in ("surgical", "icu", "asthma", "first", "multi"):
        add("Surgery", f"Has {pid} undergone any surgery?", f"Yes, {len(sur)} operation(s)." if sur else "No surgery is recorded.", pid, ["surgeries.csv"])
        if sur:
            add("Surgery", f"What operations has {pid} undergone?", _list([f"{x['name']} on {x['date']}" for x in sur]), pid, [x["surgery_id"] for x in sur])
            add("Surgery", f"Who performed {pid}'s most recent operation?", f"{sur[-1]['surgeon']} performed {sur[-1]['name']} on {sur[-1]['date']}.", pid, [sur[-1]["surgery_id"]])
            add("Surgery", f"When was {pid}'s first operation performed?", f"{sur[0]['date']} ({sur[0]['name']}).", pid, [sur[0]["surgery_id"]])
            add("Surgery", f"Were there any postoperative complications for {pid}?",
                _list([f"{x['name']} ({x['date']}): {x['complications']}" for x in sur if x["complications"] != "None"], "No - all operations were uncomplicated."), pid, ["surgeries.csv"])
        add("Hospitalization", f"How many times was {pid} admitted to the hospital?", f"{len(adms)} admission(s).", pid, ["admissions.csv"])
        if adms:
            la = adms[-1]
            add("Hospitalization", f"What was the reason for {pid}'s last admission?", f"{la['admitted']}: {la['diagnosis']} - presenting complaint: {la['reason']}", pid, [la["admission_id"]])
            add("Hospitalization", f"What was {pid}'s condition at discharge after the last admission?", f"{la['discharge_condition']} ({la['status']}).", pid, [la["admission_id"]])
            prior = mh[mh.visit_date < la["admitted"]]
            if len(prior):
                pr = prior.iloc[-1]
                add("Complex", f"What was {pid}'s condition before the last hospitalization?",
                    f"Last visit before admission was on {pr.visit_date} ({pr.visit_type}, {pr.diagnosis}, status: {pr.condition_status}).", pid, [pr.encounter_id])
        icu = [a for a in adms if a["icu"] == "Yes"]
        add("Hospitalization", f"Was {pid} ever admitted to the ICU?", ("Yes: " + _list([f"{a['admitted']} ({a['diagnosis']}, {a['icu_days']} ICU day(s))" for a in icu])) if icu else "No ICU admission recorded.",
            pid, ["admissions.csv"])
        if sur and any(x["complications"] != "None" for x in sur):
            add("Complex", f"Did {pid} develop any complications after surgery?",
                _list([f"Yes - {x['complications']} after {x['name']} ({x['date']})" for x in sur if x["complications"] != "None"]), pid, ["surgeries.csv", "discharge_summaries.json"])
    if key in ("dead_hosp", "dead_out", "first", "healthy"):
        mr = b["mortality_records"]
        add("Mortality", f"Is {pid} alive or deceased?", f"Deceased (date of death {p['deceased_date']})." if p["patient_status"] == "Deceased" else f"Alive - status {p['patient_status']}.",
            pid, ["patient_index.csv"])
        if len(mr):
            r = mr.iloc[0]
            add("Mortality", f"When did {pid} die?", f"{r.date_of_death}, at age {r.age_at_death} ({r.place_of_death}).", pid, [r.mortality_id])
            add("Mortality", f"What was the recorded primary cause of death for {pid}?", r.primary_cause, pid, [r.mortality_id])
            add("Mortality", f"What were the contributing conditions in {pid}'s death?", r.contributing_conditions, pid, [r.mortality_id])
            add("Mortality", f"{pid} ki maut kaise hui?", f"{r.primary_cause} - {r.date_of_death} ({r.death_type}). (Answer in Hindi/Hinglish.)", pid, [r.mortality_id], lang="Hinglish")
    if key == "child":
        v = b["vaccination_records"].sort_values("vaccination_date")
        add("Patient History", f"Which vaccines has {pid} received?", _list([f"{r.vaccine_name} {r.dose} ({r.vaccination_date})" for r in v.itertuples()]), pid, ["vaccination_records.csv"])
        add("Patient History", f"{pid} बच्चे को कौन-कौन से टीके लगे हैं?", _list([f"{r.vaccine_name} {r.dose}" for r in v.itertuples()]) + " (उत्तर हिंदी में दें।)", pid,
            ["vaccination_records.csv"], lang="Hindi")
    # ---- multilingual phrasings (expected answer in English facts; the chatbot should reply in the question's language)
    if key == "first":
        add("Patient History", f"{pid} ki medical history kya hai?", "Diagnoses: " + _list(f"{c['diagnosis']} ({c['first_recorded'][:4]})" for c in conds) + ". (Reply in Hinglish.)",
            pid, ["medical_history.csv"], lang="Hinglish")
        add("Patient History", f"{pid} पहली बार अस्पताल में कब रजिस्टर हुए थे?", f"{p['registration_date']} (उत्तर हिंदी में)", pid, ["patient_index.csv"], lang="Hindi")
    if key == "asthma":
        add("Hospitalization", f"{pid} ला किती वेळा रुग्णालयात दाखल केले होते?", f"{len(adms)} वेळा ({len(adms)} admissions). (उत्तर मराठीत)", pid, ["admissions.csv"], lang="Marathi")
    if key == "surgical" and sur:
        add("Surgery", f"{pid} का ऑपरेशन किस डॉक्टर ने किया था?", _list([f"{x['name']} ({x['date']}): {x['surgeon']}" for x in sur]) + " (उत्तर हिंदी में)", pid,
            [x["surgery_id"] for x in sur], lang="Hindi")
    if key == "dead_hosp" and len(b["mortality_records"]):
        r = b["mortality_records"].iloc[0]
        add("Mortality", f"{pid} எப்போது இறந்தார், காரணம் என்ன?", f"{r.date_of_death}: {r.primary_cause}. (பதில் தமிழில்)", pid, [r.mortality_id], lang="Tamil")
    if key == "child":
        v = b["vaccination_records"]
        add("Patient History", f"{pid} কোন কোন টিকা পেয়েছে?", _list([f"{r.vaccine_name} {r.dose}" for r in v.itertuples()]) + " (উত্তর বাংলায়)", pid,
            ["vaccination_records.csv"], lang="Bengali")
    if key == "diabetic":
        t2 = [c for c in conds if c["code"].startswith(("E10", "E11"))]
        if t2:
            add("Diagnosis", f"{pid} కి షుగర్ వ్యాధి ఎప్పుడు నిర్ధారణ అయింది?", f"{t2[0]['diagnosis']} - {t2[0]['first_recorded']} (జవాబు తెలుగులో)", pid,
                ["medical_history.csv"], lang="Telugu")
        add("Treatment", f"{pid} abhi kaun si dawaiyan le rahe hain?", _list([m["medication"] for m in meds["current"]]) + ". (Reply in Hinglish.)", pid,
            ["medications.csv"], lang="Hinglish")
    if key == "healthy":
        add("Patient History", f"Does {pid} have any medical problems?", "No disease is recorded; all visits were preventive (" + _list(mh.visit_type) + ").", pid, ["medical_history.csv"])
    if key == "multi":
        add("Patient History", f"{pid} चे सध्याचे आजार कोणते आहेत?", _list([c["diagnosis"] for c in conds if c["currently_active"]]) + " (उत्तर मराठीत द्या.)", pid, ["medical_history.csv"], lang="Marathi")
        add("Treatment", f"{pid} இப்போது என்ன மருந்துகள் சாப்பிடுகிறார்?", _list([m["medication"] for m in meds["current"]]) + " (பதில் தமிழில்.)", pid, ["medications.csv"], lang="Tamil")


def hospital_questions(s: Store):
    pol = s.j("hospital_policies")
    docs = s.t("doctors")
    act = docs[docs.doctor_status.isin(["Active", "On Leave"])]
    os_ = s.t("operation_schedule")
    gi = pol["general_information"]
    add("Hospital Information", "What are the hospital's visiting hours?", "; ".join(f"{k.replace('_', ' ')}: {v}" for k, v in gi["visiting_hours"].items()), None, ["hospital_policies.json"])
    add("Hospital Information", "अस्पताल में मरीज़ से मिलने का समय क्या है?", pol["translations"]["hi"]["visiting_hours"], None, ["hospital_policies.json"], lang="Hindi")
    card = act[act.department == "Cardiology"]
    add("Hospital Information", "What is the cardiologist's consultation fee?", _list([f"{r.doctor_name} ({r.specialization}): ₹{r.consultation_fee}" for r in card.itertuples()]), None, ["doctors.csv"])
    mon = act[act.availability_days.str.contains("Mon")]
    add("Hospital Information", "Which doctors are available on Monday?",
        f"{len(mon)} doctors: " + _list([f"{r.doctor_name} ({r.department}, {r.consultation_start_time}-{r.consultation_end_time})" for r in mon.itertuples()]), None, ["doctors.csv"])
    add("Hospital Information", "What is the general ward charge?", pol["fees"]["room_charges_per_day"]["general_ward"]["display"] + " per day (plus nursing " +
        pol["fees"]["nursing_charges_per_day"]["display"] + " per day).", None, ["hospital_policies.json"])
    add("Hospital Information", "What is the ICU charge per day?", pol["fees"]["room_charges_per_day"]["icu"]["display"], None, ["hospital_policies.json"])
    add("Hospital Information", "What are the requirements before surgery?", pol["operation_and_surgery_rules"]["preoperative_consultation"] + " Investigations: " +
        _list(pol["operation_and_surgery_rules"]["preoperative_investigations"]) + ". Consent: " + pol["operation_and_surgery_rules"]["consent_requirements"], None, ["hospital_policies.json"])
    add("Hospital Information", "What are the emergency admission rules?", _list(pol["emergency_policies"]["emergency_admission_process"]), None, ["hospital_policies.json"])
    add("Hospital Information", "What documents are needed for new patient registration?", _list(pol["patient_registration"]["required_documents"]), None, ["hospital_policies.json"])
    add("Hospital Information", "What is the appointment cancellation policy?", pol["appointment_rules"]["cancellation_policy"], None, ["hospital_policies.json"])
    add("Hospital Information", "What is the new patient registration fee?", pol["fees"]["new_patient_registration"]["display"], None, ["hospital_policies.json"])
    add("Hospital Information", "What is the MRI charge?", pol["fees"]["imaging_charges"]["mri"]["display"], None, ["hospital_policies.json"])
    add("Hospital Information", "Which payment methods are accepted?", _list(pol["insurance_and_billing"]["payment_methods"]), None, ["hospital_policies.json"])
    add("Hospital Information", "How does cashless insurance work?", _list(pol["insurance_and_billing"]["cashless_process"]), None, ["hospital_policies.json"])
    add("Hospital Information", "What is the ambulance number?", pol["general_information"]["contact"]["ambulance"], None, ["hospital_policies.json"])
    add("Hospital Information", "रुग्णालयात रुग्णांना भेटण्याची वेळ काय आहे?", pol["translations"]["mr"]["visiting_hours"], None, ["hospital_policies.json"], lang="Marathi")
    add("Hospital Information", "सामान्य वार्ड का एक दिन का चार्ज कितना है?", pol["fees"]["room_charges_per_day"]["general_ward"]["display"] + " प्रति दिन (उत्तर हिंदी में)", None,
        ["hospital_policies.json"], lang="Hindi")
    add("Hospital Information", "Naye patient ka registration fee kitna hai?", pol["fees"]["new_patient_registration"]["display"] + " (Reply in Hinglish.)", None,
        ["hospital_policies.json"], lang="Hinglish")
    add("Hospital Information", "இந்த மருத்துவமனையில் அவசர சிகிச்சை எப்போது கிடைக்கும்?", pol["translations"]["ta"]["emergency"], None, ["hospital_policies.json"], lang="Tamil")
    surgeons = act[act.performs_surgery == "Yes"]
    monop = surgeons[surgeons.operation_days.str.contains("Mon")]
    add("Operation Schedule", "Which doctors perform operations on Monday?", _list([f"{r.doctor_name} ({r.specialization}, {r.operation_start_time}-{r.operation_end_time})" for r in monop.itertuples()]),
        None, ["doctors.csv"])
    ic = surgeons[surgeons.department == "Cardiology"]
    add("Operation Schedule", "Monday ko kaun se doctor operation karte hain?", _list([f"{r.doctor_name} ({r.specialization})" for r in monop.itertuples()]) + " (Reply in Hinglish.)",
        None, ["doctors.csv"], lang="Hinglish")
    add("Operation Schedule", "What is the operation timing of the cardiologist?", _list([f"{r.doctor_name}: {r.operation_days}, {r.operation_start_time}-{r.operation_end_time} (Cath lab CATH-1)" for r in ic.itertuples()]),
        None, ["doctors.csv"])
    wed = [f"{k} ({v['name']}): {v['weekly_allocation']['Wed']}" for k, v in gi["operation_theatres"].items() if "Wed" in v["weekly_allocation"]]
    add("Operation Schedule", "Which operation theatres are available on Wednesday?", _list(wed), None, ["hospital_policies.json"])
    last_month = (config.REFERENCE_DATE.replace(day=1) - timedelta(days=1))
    lm = os_[(os_.schedule_status == "Completed") & os_.operation_date.str.startswith(last_month.strftime("%Y-%m"))]
    add("Operation Schedule", f"How many operations were completed last month ({last_month.strftime('%B %Y')})?", f"{len(lm)} completed operations.", None, ["operation_schedule.csv"])
    fut = os_[os_.schedule_status == "Scheduled"].sort_values("operation_date")
    if len(fut):
        r = fut.iloc[0]
        add("Operation Schedule", "What is the next scheduled operation?", f"{r.operation_date} {r.operation_start_time}-{r.operation_end_time}: {r.operation_type} by {r.doctor_name} in {r.operation_theatre_id} (patient {r.user_id}).",
            None, [r.schedule_id])
    canc = os_[os_.schedule_status == "Cancelled"]
    add("Operation Schedule", "How many operations have been cancelled historically?", f"{len(canc)} cancelled bookings.", None, ["operation_schedule.csv"])
    leave = docs[docs.doctor_status == "On Leave"]
    add("Hospital Information", "Which doctors are currently on leave?", _list([f"{r.doctor_name} ({r.department})" for r in leave.itertuples()], "None"), None, ["doctors.csv"])


def aggregate_questions(s: Store):
    pi, mh, adm = s.t("patient_index"), s.t("medical_history"), s.t("admissions")
    add("Statistics", "How many patients are registered in the hospital database?", f"{len(pi)} patients.", None, ["patient_index.csv"])
    add("Statistics", "How many patients are deceased?", f"{(pi.patient_status == 'Deceased').sum()} patients.", None, ["patient_index.csv", "mortality_records.csv"])
    yr = str(config.REFERENCE_DATE.year - 1)
    add("Statistics", f"How many admissions were there in {yr}?", f"{adm.admission_date.str.startswith(yr).sum()} admissions.", None, ["admissions.csv"])
    dengue = mh[(mh.diagnosis_code == "A90") & mh.condition_status.str.startswith("Active")]
    add("Statistics", "How many dengue cases were recorded?", f"{len(dengue)} dengue episodes.", None, ["medical_history.csv"])
    top = mh[mh.diagnosis_category != "Preventive"].diagnosis.value_counts().head(5)
    add("Statistics", "What are the five most common diagnoses (by encounters)?", _list([f"{k} ({v})" for k, v in top.items()]), None, ["medical_history.csv"])


def build(directory=None) -> list[dict]:
    Q.clear()
    s = Store(directory)
    picks = pick_patients(s)
    for key, pid in picks.items():
        patient_questions(s, key, pid)
    hospital_questions(s)
    aggregate_questions(s)
    return Q


def write(directory=None):
    qs = build(directory)
    meta = {"description": "Chatbot evaluation questions. Expected answers are computed directly from the synthetic dataset files.",
            "total_questions": len(qs), "categories": pd.Series([q["category"] for q in qs]).value_counts().to_dict(),
            "languages": pd.Series([q["language"] for q in qs]).value_counts().to_dict(), "questions": qs}
    write_json(meta, "chatbot_test_queries.json", out_dir=None if directory is None else __import__("pathlib").Path(directory), indent=2)
    return len(qs)
