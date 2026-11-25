"""Central configuration for the synthetic hospital dataset generator.

Every knob that shapes the dataset lives here so a run is fully reproducible
from (code, config, seed). Re-running overwrites the output files wholesale,
so regeneration never creates duplicate records.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "data" / "knowledge"
META_DIR = OUT_DIR / "metadata"

SEED = 20261125
TOTAL_PATIENTS = 10_000
HISTORY_START = date(2006, 1, 1)
REFERENCE_DATE = date(2026, 11, 25)        # "today" for ages, statuses, future schedules
FUTURE_SCHEDULE_END = date(2027, 1, 31)    # future operation-theatre bookings run until here

HOSPITAL_NAME = "Aranya Multispeciality Hospital (Synthetic)"
HOSPITAL_CITY = "Pune"

# Age (as of REFERENCE_DATE) distribution for LIVING patients: (min_age, max_age, weight)
AGE_BANDS = [
    (0, 0, 0.030),     # newborns / infants
    (1, 12, 0.120),    # children
    (13, 19, 0.080),   # teenagers
    (20, 39, 0.270),   # young adults
    (40, 59, 0.270),   # middle-aged
    (60, 79, 0.190),   # seniors
    (80, 98, 0.040),   # very elderly
]
GENDER_WEIGHTS = {"Male": 0.49, "Female": 0.50, "Other": 0.01}
# Approximate Indian ABO/Rh distribution
BLOOD_GROUP_WEIGHTS = {"O+": 0.36, "B+": 0.32, "A+": 0.21, "AB+": 0.07, "O-": 0.015, "B-": 0.012, "A-": 0.009, "AB-": 0.004}

# Mortality: share of patients who die between HISTORY_START and REFERENCE_DATE, and cause mix
MORTALITY_RATE = 0.07
DEATH_CAUSE_WEIGHTS = {
    "cardiovascular": 0.28, "cancer": 0.20, "stroke": 0.12, "respiratory": 0.12,
    "kidney": 0.08, "infection": 0.08, "accident": 0.06, "neuro_degenerative": 0.04, "liver": 0.02,
}
IN_HOSPITAL_DEATH_SHARE = 0.62

# Patient "journey profiles": how medically busy a patient's 20 years are
PROFILE_WEIGHTS = {
    "one_time": 0.20,        # single visit
    "occasional": 0.33,      # 2-5 visits, acute illnesses / checkups
    "regular": 0.27,         # 6-20 visits, one chronic condition
    "chronic_multi": 0.15,   # 20-50 visits, several chronic conditions
    "complex": 0.05,         # heavy users: cancer, CKD, heart failure, rare disease
}
VISIT_TARGETS = {
    "one_time": (1, 1), "occasional": (2, 5), "regular": (6, 20),
    "chronic_multi": (20, 50), "complex": (25, 60),
}
RARE_DISEASE_RATE = 0.012
HOUSEHOLD_LINK_RATE = 0.28    # share of patients who belong to a multi-patient family household

# Doctors / staff
DOCTOR_COUNT = 84
STAFF_COUNT = 320
DEPARTMENTS = [
    "General Medicine", "Cardiology", "Neurology", "Orthopedics", "Pediatrics", "Obstetrics & Gynecology",
    "Dermatology", "Oncology", "Gastroenterology", "Nephrology", "Pulmonology", "Psychiatry",
    "General Surgery", "Emergency Medicine", "Ophthalmology", "ENT", "Endocrinology", "Urology",
    "Cardiothoracic Surgery", "Anesthesiology", "Radiology",
]
# How many doctors per department (sums to DOCTOR_COUNT)
DEPARTMENT_SIZES = {
    "General Medicine": 8, "Cardiology": 5, "Neurology": 4, "Orthopedics": 5, "Pediatrics": 6,
    "Obstetrics & Gynecology": 5, "Dermatology": 3, "Oncology": 4, "Gastroenterology": 3, "Nephrology": 3,
    "Pulmonology": 3, "Psychiatry": 3, "General Surgery": 5, "Emergency Medicine": 6, "Ophthalmology": 3,
    "ENT": 3, "Endocrinology": 3, "Urology": 3, "Cardiothoracic Surgery": 2, "Anesthesiology": 5, "Radiology": 2,
}
SURGICAL_DEPARTMENTS = {
    "General Surgery", "Orthopedics", "Obstetrics & Gynecology", "Cardiology", "Cardiothoracic Surgery",
    "Ophthalmology", "ENT", "Oncology", "Urology",
}

# Operation theatres and their weekly department allocation (synthetic). OT-E and CATH-1 handle emergencies 24x7.
THEATRES = {
    "OT-1": {"name": "Main OT 1", "allocation": {d: "General Surgery" for d in ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]}},
    "OT-2": {"name": "Main OT 2", "allocation": {"Mon": "Orthopedics", "Tue": "Obstetrics & Gynecology", "Wed": "Orthopedics",
                                                  "Thu": "Obstetrics & Gynecology", "Fri": "Orthopedics", "Sat": "Obstetrics & Gynecology"}},
    "OT-3": {"name": "Main OT 3", "allocation": {"Mon": "Oncology", "Tue": "Cardiothoracic Surgery", "Wed": "Oncology",
                                                  "Thu": "Cardiothoracic Surgery", "Fri": "Oncology", "Sat": "Urology"}},
    "OT-4": {"name": "Minor OT (Eye & ENT)", "allocation": {"Mon": "Ophthalmology", "Tue": "ENT", "Wed": "Ophthalmology",
                                                             "Thu": "ENT", "Fri": "Ophthalmology", "Sat": "ENT"}},
    "OT-5": {"name": "Main OT 5", "allocation": {"Mon": "Urology", "Tue": "Orthopedics", "Wed": "Obstetrics & Gynecology",
                                                  "Thu": "Urology", "Sat": "Orthopedics"}},   # Friday: maintenance
    "CATH-1": {"name": "Cardiac Catheterisation Lab", "allocation": {d: "Cardiology" for d in ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]}},
    "OT-E": {"name": "Emergency OT (24x7)", "allocation": {d: "All departments (emergency)" for d in ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]}},
}

# Fees are expressed at REFERENCE_DATE price levels; historical bills are deflated by this annual rate.
ANNUAL_PRICE_INFLATION = 0.06
UPI_AVAILABLE_FROM = date(2016, 8, 25)
COVID_WINDOW = (date(2020, 3, 10), date(2023, 6, 30))
COVID_VACCINE_FROM = date(2021, 1, 16)

# Share of patients whose preferred language is NOT English is driven by state (see generate_patients.py).
CLINICAL_NOTE_SAMPLE_RATE = 0.30   # share of routine OPD follow-ups that also get a long-form clinical note


def as_dict() -> dict:
    """Serialisable snapshot written to metadata/generation_config.json."""
    return {
        "seed": SEED, "total_patients": TOTAL_PATIENTS,
        "history_start": HISTORY_START.isoformat(), "history_end_reference_date": REFERENCE_DATE.isoformat(),
        "future_schedule_end": FUTURE_SCHEDULE_END.isoformat(), "hospital_name": HOSPITAL_NAME,
        "age_bands_living_patients": [{"min": a, "max": b, "weight": w} for a, b, w in AGE_BANDS],
        "gender_weights": GENDER_WEIGHTS, "blood_group_weights": BLOOD_GROUP_WEIGHTS,
        "mortality_rate": MORTALITY_RATE, "death_cause_weights": DEATH_CAUSE_WEIGHTS,
        "in_hospital_death_share": IN_HOSPITAL_DEATH_SHARE,
        "journey_profile_weights": PROFILE_WEIGHTS, "visit_targets_per_profile": {k: list(v) for k, v in VISIT_TARGETS.items()},
        "rare_disease_rate": RARE_DISEASE_RATE, "household_link_rate": HOUSEHOLD_LINK_RATE,
        "doctor_count": DOCTOR_COUNT, "staff_count": STAFF_COUNT, "department_count": len(DEPARTMENTS),
        "departments": DEPARTMENTS, "department_sizes": DEPARTMENT_SIZES,
        "operation_theatres": THEATRES, "annual_price_inflation": ANNUAL_PRICE_INFLATION,
        "notes": "All values are synthetic simulation parameters, not clinical or financial reference data.",
    }
