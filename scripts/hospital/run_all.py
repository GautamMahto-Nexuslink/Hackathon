"""Orchestrates the full generation run.  Usage:  python -m scripts.hospital.run_all [--patients N]"""
from __future__ import annotations

import argparse
import time

from . import config


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--patients", type=int, default=config.TOTAL_PATIENTS, help="override for quick test runs")
    args = ap.parse_args(argv)
    config.TOTAL_PATIENTS = args.patients
    t0 = time.time()
    from . import (generate_additional_records, generate_admissions, generate_diagnoses, generate_doctors, generate_hospital_policies,
                   generate_lab_reports, generate_medical_history, generate_medications, generate_patients, generate_surgeries)

    def step(msg):
        print(f"[{time.time() - t0:6.1f}s] {msg}", flush=True)

    step("doctors & staff")
    generate_doctors.build_doctors()
    generate_doctors.build_staff()
    generate_doctors.index_staff()
    step("patients, households, allergies, family history")
    patients = generate_patients.build_patients()
    generate_patients.assign_blood_groups()
    step(f"simulating {len(patients)} patient journeys (2006-2026)")
    generate_medical_history.simulate(patients)
    step("operation theatre allocation & schedules")
    generate_surgeries.allocate()
    generate_surgeries.add_cancelled_and_future({p["user_id"]: p for p in patients})
    step("finalising patients, relationships, family history")
    generate_patients.finalize({d["doctor_id"]: d for d in generate_doctors.DOCTORS})
    generate_medical_history.patch_family_history(patients)
    step("writing files")
    generate_diagnoses.write()
    generate_doctors.write()
    generate_patients.write()
    generate_medical_history.write()
    generate_lab_reports.write()
    generate_medications.write()
    generate_admissions.write()
    generate_surgeries.write()
    generate_additional_records.write()
    generate_hospital_policies.write()
    step("chatbot test queries")
    from . import build_metadata, generate_test_queries, validate_dataset
    n = generate_test_queries.write(config.OUT_DIR)
    step(f"{n} test queries written; building metadata")
    build_metadata.build(config.OUT_DIR)
    step("validating dataset")
    rc = validate_dataset.main(["--dir", str(config.OUT_DIR), "--patients", str(config.TOTAL_PATIENTS)])
    step("done")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
