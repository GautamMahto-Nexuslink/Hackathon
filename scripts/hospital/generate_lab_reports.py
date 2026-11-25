"""Laboratory reports: one row per reported parameter, grouped by report_id (one ordered test)."""
from __future__ import annotations

from datetime import date

from . import config
from .catalog_labs import TESTS, generate
from .util import Counter, write_csv

ROWS: list[list] = []
COLS = ["lab_id", "report_id", "user_id", "encounter_id", "test_date", "test_name", "test_code", "parameter", "result_value", "unit",
        "reference_range", "abnormal_flag", "interpretation", "ordered_by_doctor_id", "report_status"]
_lab = Counter("LAB", 9)
_rep = Counter("LR", 8)
FLAG_TEXT = {"N": "Normal", "H": "High", "L": "Low", "HH": "Critical high", "LL": "Critical low", "B": "Borderline", "A": "Abnormal"}


def order(enc: dict, code: str, st: dict, rng, test_date: date | None = None) -> list[tuple]:
    """Run one test for an encounter; returns the generated parameter tuples."""
    td = test_date or enc["date"]
    res = generate(code, st, rng)
    rep = _rep.next()
    # Reports from the last 3 days before the reference date may still be preliminary
    status = "Preliminary" if (config.REFERENCE_DATE - td).days <= 2 and rng.random() < 0.5 else ("Amended" if rng.random() < 0.01 else "Final")
    for param, val, unit, ref, flag, interp in res:
        ROWS.append([_lab.next(), rep, enc["user_id"], enc["encounter_id"], td.isoformat(), TESTS[code][0], code, param, val, unit, ref,
                     flag, interp, enc["doctor_id"], status])
    return res


def write():
    write_csv(ROWS, COLS, "lab_reports.csv")
