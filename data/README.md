# Synthetic Hospital Dataset: 10,000 patients, 2006–2026

This is a fully **synthetic**, interconnected hospital information system (HIMS) dataset. It was built to test a medical-record retrieval chatbot. The hospital is the fictional *Aranya Multispeciality Hospital (Synthetic)* in Pune.

All people, IDs, contacts, policies and fees are invented. Clinical values are simulated and simplified. **This is not a clinically validated reference and must not be used for medical decisions.**

## Quick start

```bash
uv sync                                                        # pandas, faker, numpy
uv run python scripts/generate_hospital_data.py                # about 4-5 minutes; writes data/knowledge/
uv run python scripts/validate_dataset.py                      # re-run validation on its own
uv run python scripts/generate_patient_report.py PAT000001     # chronological report (text)
uv run python scripts/generate_patient_report.py PAT000001 --format json
```

Generation is **reproducible**: the same seed produces byte-identical files, and re-running overwrites the outputs, so no duplicates are created. All parameters live in [scripts/hospital/config.py](../scripts/hospital/config.py): patient count, date window, seed, age, gender and blood-group distributions, journey profiles, visit-count bands, mortality rate and cause mix, doctor and department counts, theatre allocation, and price inflation.

The reference date is **2026-11-25**. Ages, statuses and "current" medications are computed as of this date. Operation-theatre bookings after it are marked `Future`.

## What's in `data/knowledge/`

| File | Rows | Contents |
|---|---:|---|
| `patient_index.csv` | 10,000 | Demographics, registration, status, primary doctor, insurance, preferred language, household |
| `medical_history.csv` | 161,255 | One row per encounter: visit type, department, complaint, diagnosis + ICD-10, severity, condition status, history snapshot, vitals, notes, plan, follow-up |
| `diagnoses.csv` | 135 | Disease catalog (WHO ICD-10, as used in India) with symptoms, risk factors, severity, chronic/acute |
| `lab_reports.csv` | 772,938 | One row per parameter (178,320 test reports), with reference range, flag (N/H/L/HH/LL/B/A) and interpretation |
| `medications.csv` | 117,985 | Prescriptions linked to encounters; Active / Completed / Discontinued / Changed, with reason |
| `admissions.csv` | 7,711 | Admissions with ward/ICU, length of stay, condition in/out and disposition (8 still admitted on the reference date) |
| `discharge_summaries.json` | 7,703 | Narrative summary for each completed admission |
| `surgeries.csv` | 2,034 | Operations with surgeon, anaesthesiologist, theatre, times, complications and recovery |
| `operation_schedule.csv` | 2,751 | OT timetable: Completed, Rescheduled, Cancelled, future Scheduled bookings and reserved emergency slots |
| `doctors.csv` / `staff.csv` | 84 / 320 | Doctors with fees, weekly OPD and OT timings and employment dates; nurses, technicians and other staff |
| `hospital_policies.json` | — | Hospital information, registration, appointments, fee schedule, surgery rules, rights, insurance, emergency, OT allocation, Hindi/Marathi/Tamil translations |
| `mortality_records.csv` | 738 | Cause, contributing conditions, place and type of death |
| `vital_signs.csv` | 184,704 | Triage vitals plus daily inpatient observations |
| `imaging_reports.csv` | 15,877 | X-ray, USG, CT, MRI, echo, mammography and DEXA reports with findings and impression |
| `patient_procedures.csv` | 24,377 | ECG, dialysis, chemotherapy, endoscopy, physiotherapy, transfusion, etc. |
| `referrals.csv` | 3,319 | Referrals between departments, linked to the resulting appointment |
| `billing_records.csv` / `insurance_claims.csv` | 161,255 / 5,057 | Itemised invoices; claims Approved, Partially Approved, Rejected or Pending |
| `vaccination_records.csv` | 58,274 | Childhood immunisation schedule, COVID-19, influenza and tetanus; external doses recorded from immunisation cards |
| `patient_allergies.csv` / `family_history.csv` | 2,455 / 16,468 | Allergies; family history, including diagnoses of relatives who are registered patients |
| `patient_relationships.csv` | 6,558 | Family links between registered patients (both directions) |
| `clinical_notes.json` | 49,483 | SOAP notes, including the **patient's own words in Hindi, Hinglish, Marathi, Tamil, Bengali or Telugu** with an English translation |
| `chatbot_test_queries.json` | 149 | Questions with expected answers computed from the files (English plus Hindi, Hinglish, Marathi, Tamil, Telugu and Bengali) |
| `metadata/` | — | `dataset_summary.json`, `data_dictionary.json` (every column), `generation_config.json`, `validation_report.json` |

The other files in this folder (`manual_*.md`, `sop_loto.md`, `wiki_*.md`, `circular_*.md`, `tickets.json`, `shift_chat.json`) belong to the Saathi factory-maintenance demo and are unrelated to this dataset.

**Keys:** `user_id` (PAT000001–PAT010000, issued in registration order) → `encounter_id` (ENC…) → `admission_id`, `prescription_id`, `lab_id`/`report_id`, `surgery_id` → `schedule_id`, `invoice_id` → `claim_id`. `metadata/data_dictionary.json` lists all relationships.

## How patient journeys are simulated

Each patient gets a journey profile: one-time, occasional, regular, chronic-multimorbidity or complex. The engine ([scripts/hospital/generate_medical_history.py](../scripts/hospital/generate_medical_history.py)) then plans a 20-year storyline:

- **Chronic disease with progression.** For example: type 2 diabetes → hypertension → diabetic neuropathy, nephropathy or retinopathy; hypertension → CAD → MI or heart failure; CKD stage 3 → 4 → 5 → AV fistula → dialysis; asthma and COPD exacerbations; cancer → biopsy → surgery → chemotherapy → remission or death. Risk is shaped by age, sex, BMI, smoking, alcohol, occupation and family history.
- **Acute illness.** Seasonal malaria and dengue in the monsoon, COVID-19 only from March 2020 to June 2023, plus fractures, appendicitis, snakebite (farmers) and road accidents (drivers).
- **Pregnancies.** Antenatal visits, gestational diabetes or pre-eclampsia, normal or caesarean delivery. Babies born in the hospital are registered patients linked to their mothers.
- **Children.** India UIP-style immunisation schedule; well-baby visits.
- **Deaths (7.4%).** Each has a cause-specific chain (for example HTN → CAD → fatal MI). 556 died in hospital, 46 were brought dead, and 136 deaths were reported from outside.
- **Labs follow the disease.** HbA1c follows a per-patient trajectory and drives treatment step-up (metformin → higher dose → glimepiride → DPP-4 inhibitor → insulin). eGFR declines through the CKD stages. TSH normalises on levothyroxine. Platelets dip and recover in dengue. 79% of results are normal.
- **Prescribing respects safety rules:** allergies, no beta-blockers in asthma, no metformin, NSAIDs or spironolactone at eGFR < 30, no ACE inhibitor together with an ARB, ACE inhibitors, ARBs and statins stopped in pregnancy, no valproate in women of child-bearing age, no aspirin alongside an anticoagulant, and no triptans in vascular disease.
- **Scheduling realism.** No visit falls inside another admission or after death. OPD visits fall only on days a doctor of that department consults. Doctors are used only while employed. Elective operations happen only on the surgeon's operating day in the department's allocated theatre. No surgeon, anaesthesiologist or theatre is ever double-booked.

## Validation (latest run)

`scripts/validate_dataset.py` writes `metadata/validation_report.json`. Latest result: **0 errors, 0 warnings.**

It checks:
- exactly 10,000 unique patients and required fields present
- dates parse and ages are correct (at registration, at every encounter, at death)
- foreign keys across all files
- nothing before birth or after death
- doctor-employment dates and elective-surgery weekdays
- no doctor or theatre schedule overlaps
- ICD-10 codes are well-formed, in the catalog, and match the diagnosis name
- admissions, discharges and surgeries are in chronological order, with no overlapping stays
- invoice totals add up
- mortality records are consistent
- medication-safety rules hold

## Patient report

`scripts/generate_patient_report.py PATxxxxxx` (or `--format json`) assembles 17 sections in order: basic information, registration, previous history, visits, diagnoses, chronic conditions, medications, allergies, surgeries, admissions, lab trends, imaging, family history, observations, current status, death information, and a journey summary. Everything is retrieved from the files; nothing is invented. It takes about 15 seconds, mostly to load the CSVs.

## Notes and limits

- The total size is about 445 MB. `medical_history.csv` (165 MB) and `lab_reports.csv` (106 MB) exceed GitHub's 100 MB per-file limit. Regenerate from the seed, or use Git LFS, rather than committing them directly.
- Names come from curated, region-aware Indian name lists. Faker generates the policy numbers, employee codes and vaccine batch numbers. Phone numbers use the fictional `+91 00xxx` prefix, and emails use `example.com`/`example.net`.
- Drug doses, lab reference ranges and fees are illustrative, not clinical guidance or price quotations.
