"""Diagnosis reference table (diagnoses.csv) from the catalog."""
from __future__ import annotations

from .catalog_diagnoses import DX
from .util import write_csv

COLS = ["diagnosis_id", "disease_name", "ICD-10_code", "category", "description", "typical_symptoms", "risk_factors", "severity",
        "chronic_or_acute", "primary_department"]


def rows():
    out = []
    for i, (k, d) in enumerate(sorted(DX.items(), key=lambda kv: (kv[1]["category"], kv[1]["name"])), 1):
        out.append([f"DX{i:04d}", d["name"], d["icd"], d["category"], d["description"], d["symptoms"], d["risks"], d["severity"],
                    "Chronic" if d["chronic"] else "Acute", d["dept"]])
    return out


def write():
    write_csv(rows(), COLS, "diagnoses.csv")
