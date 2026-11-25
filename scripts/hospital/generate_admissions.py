"""Admissions, discharge summaries (JSON) and mortality records."""
from __future__ import annotations

from .util import Counter, write_csv, write_json

ADMISSIONS: list[list] = []
SUMMARIES: list[dict] = []
MORTALITY: list[list] = []
_adm = Counter("ADM", 7)
_ds = Counter("DS", 7)
_mort = Counter("MORT", 5)

ADM_COLS = ["admission_id", "user_id", "encounter_id", "admission_date", "discharge_date", "admission_type", "admission_reason", "department",
            "diagnosis", "diagnosis_code", "attending_doctor_id", "ward_type", "icu_stay", "icu_days", "length_of_stay_days", "admission_condition",
            "treatment_summary", "discharge_condition", "discharge_instructions", "follow_up_date", "admission_status", "surgery_ids"]
MORT_COLS = ["mortality_id", "user_id", "date_of_death", "age_at_death", "primary_cause", "contributing_conditions", "place_of_death",
             "death_type", "hospitalization_id", "attending_doctor_id", "death_summary"]


def new_admission_id() -> str:
    return _adm.next()


def add_admission(row: dict) -> None:
    ADMISSIONS.append([row[c] for c in ADM_COLS])


def add_summary(summary: dict) -> None:
    summary = {"discharge_summary_id": _ds.next(), **summary}
    SUMMARIES.append(summary)


def add_mortality(row: dict) -> None:
    MORTALITY.append([_mort.next()] + [row[c] for c in MORT_COLS[1:]])


def write():
    write_csv(ADMISSIONS, ADM_COLS, "admissions.csv")
    write_json(SUMMARIES, "discharge_summaries.json")
    write_csv(MORTALITY, MORT_COLS, "mortality_records.csv")
