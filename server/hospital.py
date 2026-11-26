"""Hospital data layer + voice tools over the synthetic hospital dataset.

The CSVs in data/knowledge/ (about 445 MB) are loaded once into an indexed SQLite file
(data/hospital.db) so every API call and tool call is a millisecond query, not a CSV scan.
doctors.csv stays the source of truth for doctor records: writes go to SQLite and are then
exported back to the CSV atomically (see server/doctor_admin.py).

Build manually:  uv run python -m server.hospital --build
(The server also builds it in the background on start if it is missing or its schema is outdated.)
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
import threading
import time
from typing import Any

from . import config

KDIR = config.KNOWLEDGE_DIR
DB_PATH = config.DATA_DIR / "hospital.db"
REFERENCE_DATE = "2026-11-25"
SCHEMA_VERSION = "3"

TABLES = {  # table -> columns to keep (None = all). Very long free-text columns are dropped to keep the DB small.
    "patient_index": None, "diagnoses": None, "doctors": None, "operation_schedule": None, "admissions": None, "surgeries": None,
    "mortality_records": None, "patient_allergies": None, "family_history": None, "imaging_reports": None, "referrals": None,
    "insurance_claims": None, "patient_procedures": None, "vaccination_records": None, "patient_relationships": None, "staff": None,
    "billing_records": None,
    "medications": ["prescription_id", "user_id", "encounter_id", "medication_name", "generic_name", "strength", "dosage", "frequency", "route",
                    "start_date", "end_date", "prescribed_by_doctor_id", "reason_for_prescription", "medication_status", "status_reason"],
    "lab_reports": ["lab_id", "report_id", "user_id", "encounter_id", "test_date", "test_name", "test_code", "parameter", "result_value", "unit",
                    "reference_range", "abnormal_flag", "interpretation", "ordered_by_doctor_id", "report_status"],
    "medical_history": ["record_id", "user_id", "encounter_id", "visit_date", "age_at_visit", "visit_type", "department", "chief_complaint",
                        "symptoms", "diagnosis", "diagnosis_code", "diagnosis_category", "disease_severity", "condition_status",
                        "disease_onset_date", "blood_pressure", "heart_rate", "temperature", "oxygen_saturation", "weight", "bmi",
                        "clinical_notes", "doctor_id", "treatment_plan", "follow_up_required", "follow_up_date", "encounter_status", "admission_id"],
    "vital_signs": ["user_id", "encounter_id", "recorded_at", "systolic_bp", "diastolic_bp", "heart_rate", "temperature_c", "oxygen_saturation",
                    "weight_kg", "bmi", "context"],
}
JSON_TABLES = {  # JSON list files -> (table, key columns kept as columns; the full record is stored as JSON text in "doc")
    "clinical_notes": ("clinical_notes", ["note_id", "user_id", "encounter_id", "note_date", "note_type", "department", "author_doctor_id",
                                          "patient_language", "statement_language"]),
    "discharge_summaries": ("discharge_summaries", ["discharge_summary_id", "admission_id", "encounter_id", "admission_date", "discharge_date"]),
}
INDEXES = ["CREATE INDEX IF NOT EXISTS ix_{t}_user ON {t}(user_id)"]
EXTRA_INDEXES = [
    "CREATE INDEX IF NOT EXISTS ix_mh_code ON medical_history(diagnosis_code)", "CREATE INDEX IF NOT EXISTS ix_mh_date ON medical_history(visit_date)",
    "CREATE INDEX IF NOT EXISTS ix_mh_enc ON medical_history(encounter_id)", "CREATE INDEX IF NOT EXISTS ix_mh_dept ON medical_history(department, visit_date)",
    "CREATE INDEX IF NOT EXISTS ix_mh_doc ON medical_history(doctor_id)",
    "CREATE INDEX IF NOT EXISTS ix_lab_param ON lab_reports(user_id, parameter)", "CREATE INDEX IF NOT EXISTS ix_lab_date ON lab_reports(test_date)",
    "CREATE INDEX IF NOT EXISTS ix_lab_doc ON lab_reports(ordered_by_doctor_id)",
    "CREATE INDEX IF NOT EXISTS ix_os_date ON operation_schedule(operation_date)", "CREATE INDEX IF NOT EXISTS ix_os_doc ON operation_schedule(doctor_id)",
    "CREATE INDEX IF NOT EXISTS ix_pi_name ON patient_index(first_name, last_name)", "CREATE INDEX IF NOT EXISTS ix_pi_reg ON patient_index(registration_date)",
    "CREATE INDEX IF NOT EXISTS ix_pi_doc ON patient_index(primary_doctor_id)", "CREATE INDEX IF NOT EXISTS ix_pi_phone ON patient_index(phone_number)",
    "CREATE INDEX IF NOT EXISTS ix_adm_date ON admissions(admission_date)", "CREATE INDEX IF NOT EXISTS ix_adm_doc ON admissions(attending_doctor_id)",
    "CREATE INDEX IF NOT EXISTS ix_srg_date ON surgeries(surgery_date)", "CREATE INDEX IF NOT EXISTS ix_srg_doc ON surgeries(surgeon_id)",
    "CREATE INDEX IF NOT EXISTS ix_rx_date ON medications(start_date)", "CREATE INDEX IF NOT EXISTS ix_rx_doc ON medications(prescribed_by_doctor_id)",
    "CREATE INDEX IF NOT EXISTS ix_bill_date ON billing_records(invoice_date)", "CREATE INDEX IF NOT EXISTS ix_bill_enc ON billing_records(encounter_id)",
    "CREATE INDEX IF NOT EXISTS ix_doc_id ON doctors(doctor_id)", "CREATE INDEX IF NOT EXISTS ix_ds_adm ON discharge_summaries(admission_id)",
    "CREATE INDEX IF NOT EXISTS ix_lab_test ON lab_reports(test_name, report_id)", "CREATE INDEX IF NOT EXISTS ix_lab_flag ON lab_reports(test_date, abnormal_flag)",
    "CREATE INDEX IF NOT EXISTS ix_mh_cat ON medical_history(diagnosis_category, diagnosis_code, user_id)",
    "CREATE INDEX IF NOT EXISTS ix_mh_visit_cov ON medical_history(visit_date, visit_type, user_id, department)",
]
DERIVED = [  # small helper tables derived from medical_history (rebuilt with the DB; safe to recreate)
    "CREATE TABLE IF NOT EXISTS first_visits AS SELECT user_id, MIN(visit_date) f FROM medical_history GROUP BY user_id",
    "CREATE INDEX IF NOT EXISTS ix_fv_user ON first_visits(user_id)",
    "CREATE TABLE IF NOT EXISTS patient_years AS SELECT DISTINCT user_id, CAST(substr(visit_date,1,4) AS INTEGER) y FROM medical_history",
    "CREATE INDEX IF NOT EXISTS ix_py ON patient_years(user_id, y)",
]


def ensure_indexes() -> None:
    """Idempotently add indexes/derived tables to an existing DB (no full rebuild needed)."""
    with WRITE_LOCK:
        c = sqlite3.connect(DB_PATH, timeout=30)
        for ix in EXTRA_INDEXES + DERIVED:
            c.execute(ix)
        c.commit()
        c.execute("ANALYZE")
        c.close()

_state = {"ready": False, "building": False, "error": None, "generation": 0}
_lock = threading.Lock()
WRITE_LOCK = threading.Lock()        # serialises every write to hospital.db (doctor management)
_local = threading.local()
_policies: dict | None = None


# ---------------------------------------------------------------- database
def dataset_present() -> bool:
    return (KDIR / "patient_index.csv").exists() and (KDIR / "medical_history.csv").exists()


def build_db(verbose: bool = False) -> None:
    import pandas as pd

    tmp = DB_PATH.with_suffix(".building")
    if tmp.exists():
        tmp.unlink()
    con = sqlite3.connect(tmp)
    con.execute("PRAGMA journal_mode=OFF")
    con.execute("PRAGMA synchronous=OFF")
    t0 = time.time()
    for table, cols in TABLES.items():
        if not (KDIR / f"{table}.csv").exists():
            continue
        first = True
        for chunk in pd.read_csv(KDIR / f"{table}.csv", dtype=str, keep_default_na=False, usecols=cols, chunksize=100_000):
            chunk.to_sql(table, con, if_exists="replace" if first else "append", index=False)
            first = False
        if "user_id" in pd.read_csv(KDIR / f"{table}.csv", nrows=1).columns:
            con.execute(INDEXES[0].format(t=table))
        if verbose:
            print(f"  {table} loaded ({time.time() - t0:.0f}s)", flush=True)
    for src, (table, keys) in JSON_TABLES.items():
        path = KDIR / f"{src}.json"
        if not path.exists():
            continue
        items = json.loads(path.read_text(encoding="utf-8"))
        uid = "user_id" if "user_id" in keys else None
        cols = keys + (["user_id"] if not uid else []) + ["doc"]
        con.execute(f"CREATE TABLE {table} ({', '.join(c + ' TEXT' for c in cols)})")
        rows = [[str(x.get(k, "") or "") for k in keys] + ([x.get("patient_id", "")] if not uid else []) + [json.dumps(x, ensure_ascii=False)] for x in items]
        con.executemany(f"INSERT INTO {table} VALUES ({','.join('?' * len(cols))})", rows)
        con.execute(INDEXES[0].format(t=table))
        del items, rows
        if verbose:
            print(f"  {table} loaded ({time.time() - t0:.0f}s)", flush=True)
    for ix in EXTRA_INDEXES + DERIVED:
        con.execute(ix)
    con.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
    con.execute("INSERT INTO meta VALUES ('schema_version', ?), ('built_at', ?)", (SCHEMA_VERSION, time.strftime("%Y-%m-%dT%H:%M:%S")))
    con.commit()
    con.execute("ANALYZE")
    con.close()
    tmp.replace(DB_PATH)
    _state["generation"] += 1           # forces every thread to reopen its connection on the new file


def _db_schema_version() -> str | None:
    try:
        c = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        v = c.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
        c.close()
        return v[0] if v else None
    except sqlite3.Error:
        return None


def ensure_db_async() -> None:
    """Start a background build if the DB is missing or was built with an older schema (called at server startup)."""
    if DB_PATH.exists() and _db_schema_version() == SCHEMA_VERSION:
        _state["ready"] = True
        return
    if not dataset_present():
        _state["error"] = "Hospital dataset not found in data/knowledge/ (run scripts/generate_hospital_data.py)."
        return

    def run():
        _state["building"] = True
        _state["ready"] = False
        try:
            build_db()
            _state["ready"] = True
        except Exception as e:  # noqa: BLE001
            _state["error"] = f"Hospital DB build failed: {e}"
        finally:
            _state["building"] = False

    threading.Thread(target=run, daemon=True, name="hospital-db-build").start()


def status() -> dict:
    ready = _state["ready"] or (DB_PATH.exists() and not _state["building"] and _db_schema_version() == SCHEMA_VERSION)
    return {"ready": ready, "building": _state["building"], "error": _state["error"]}


def _con() -> sqlite3.Connection:
    c = getattr(_local, "con", None)
    if c is None or getattr(_local, "gen", -1) != _state["generation"]:
        c = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, check_same_thread=False)
        c.row_factory = sqlite3.Row
        _local.con, _local.gen = c, _state["generation"]
    return c


def write_connection() -> sqlite3.Connection:
    """New read-write connection; callers must hold WRITE_LOCK and close it."""
    c = sqlite3.connect(DB_PATH, timeout=10)
    c.row_factory = sqlite3.Row
    return c


def q(sql: str, args: tuple = ()) -> list[dict]:
    return [dict(r) for r in _con().execute(sql, args).fetchall()]


def q1(sql: str, args: tuple = ()):
    r = _con().execute(sql, args).fetchone()
    return r[0] if r else None


def policies() -> dict:
    global _policies
    if _policies is None:
        _policies = json.loads((KDIR / "hospital_policies.json").read_text(encoding="utf-8"))
    return _policies


# ---------------------------------------------------------------- helpers
def norm_pid(x: Any) -> str | None:
    """'PAT000018', 'pat 18', 'patient 18', 'P-A-T one eight' (digits) -> PAT000018."""
    digits = "".join(re.findall(r"\d", str(x or "")))
    if not digits:
        return None
    n = int(digits)
    return f"PAT{n:06d}" if 1 <= n <= 999_999 else None


def _doc_names() -> dict[str, str]:
    from . import cache
    return cache.cached("doc_names", lambda: {r["doctor_id"]: f"{r['doctor_name']} ({r['specialization']})"
                                              for r in q("SELECT doctor_id, doctor_name, specialization FROM doctors")})


def _patient(pid: str) -> dict | None:
    r = q("SELECT * FROM patient_index WHERE user_id=?", (pid,))
    return r[0] if r else None


def _not_found(raw) -> dict:
    return {"error": f"No patient found for '{raw}'. Patient IDs look like PAT000123 (PAT000001 onwards). "
                     "Use find_patients to search by name."}


def _conditions(pid: str) -> list[dict]:
    rows = q("""SELECT m.diagnosis, m.diagnosis_code, m.diagnosis_category, MIN(m.visit_date) first, MAX(m.visit_date) last, COUNT(*) n,
                       d.chronic_or_acute chronic
                FROM medical_history m LEFT JOIN diagnoses d ON d."ICD-10_code" = m.diagnosis_code
                WHERE m.user_id=? AND m.diagnosis_category != 'Preventive' AND m.diagnosis_code != 'Z38.0'
                GROUP BY m.diagnosis_code ORDER BY first""", (pid,))
    out = []
    for r in rows:
        last_status = q1("SELECT condition_status FROM medical_history WHERE user_id=? AND diagnosis_code=? ORDER BY visit_date DESC LIMIT 1",
                         (pid, r["diagnosis_code"]))
        out.append(dict(diagnosis=r["diagnosis"], code=r["diagnosis_code"], type=r["chronic"], first_recorded=r["first"], last_recorded=r["last"],
                        encounters=r["n"], latest_status=last_status))
    return out


# ---------------------------------------------------------------- tools
def hospital_overview(year: str | None = None, condition: str | None = None) -> dict:
    out: dict[str, Any] = {"dataset": "Synthetic data for Aranya Multispeciality Hospital (fictional), 2006-01-01 to 2026-11-25"}
    out["patients"] = {r["patient_status"]: r["n"] for r in q("SELECT patient_status, COUNT(*) n FROM patient_index GROUP BY 1")}
    out["patients"]["total_registered"] = q1("SELECT COUNT(*) FROM patient_index")
    out["patients_by_gender"] = {r["gender"]: r["n"] for r in q("SELECT gender, COUNT(*) n FROM patient_index GROUP BY 1")}
    out["total_hospital_visits_encounters"] = q1("SELECT COUNT(*) FROM medical_history")
    out["total_admissions"] = q1("SELECT COUNT(*) FROM admissions")
    out["total_operations"] = q1("SELECT COUNT(*) FROM surgeries")
    out["total_deaths"] = q1("SELECT COUNT(*) FROM mortality_records")
    out["doctors"] = {r["doctor_status"]: r["n"] for r in q("SELECT doctor_status, COUNT(*) n FROM doctors GROUP BY 1")}
    if year:
        y = str(year)[:4]
        out[f"year_{y}"] = {
            "visits": q1("SELECT COUNT(*) FROM medical_history WHERE substr(visit_date,1,4)=?", (y,)),
            "distinct_patients_seen": q1("SELECT COUNT(DISTINCT user_id) FROM medical_history WHERE substr(visit_date,1,4)=?", (y,)),
            "new_registrations": q1("SELECT COUNT(*) FROM patient_index WHERE substr(registration_date,1,4)=?", (y,)),
            "admissions": q1("SELECT COUNT(*) FROM admissions WHERE substr(admission_date,1,4)=?", (y,)),
            "operations": q1("SELECT COUNT(*) FROM surgeries WHERE substr(surgery_date,1,4)=?", (y,)),
            "deaths": q1("SELECT COUNT(*) FROM mortality_records WHERE substr(date_of_death,1,4)=?", (y,)),
            "top_diagnoses": q("""SELECT diagnosis, COUNT(*) visits FROM medical_history WHERE substr(visit_date,1,4)=? AND diagnosis_category!='Preventive'
                                  GROUP BY diagnosis ORDER BY visits DESC LIMIT 5""", (y,)),
        }
    if condition:
        like = f"%{condition.strip()}%"
        codes = q("""SELECT "ICD-10_code" code, disease_name FROM diagnoses WHERE disease_name LIKE ? OR "ICD-10_code" LIKE ? OR category LIKE ?""",
                  (like, like, like))
        if not codes:
            out["condition"] = {"query": condition, "error": "No matching diagnosis in the catalog"}
        else:
            cl = [c["code"] for c in codes]
            ph = ",".join("?" * len(cl))
            pts = q1(f"SELECT COUNT(DISTINCT user_id) FROM medical_history WHERE diagnosis_code IN ({ph})", tuple(cl))
            dead = q1(f"""SELECT COUNT(DISTINCT m.user_id) FROM medical_history m JOIN patient_index p USING(user_id)
                          WHERE m.diagnosis_code IN ({ph}) AND p.patient_status='Deceased'""", tuple(cl))
            out["condition"] = {"query": condition, "matched_diagnoses": [c["disease_name"] for c in codes][:8],
                                "patients_ever_diagnosed": pts, "of_whom_deceased": dead,
                                "encounters": q1(f"SELECT COUNT(*) FROM medical_history WHERE diagnosis_code IN ({ph})", tuple(cl))}
    return out


def find_patients(name: str | None = None, city: str | None = None, condition: str | None = None, status: str | None = None,
                  min_age: int | None = None, max_age: int | None = None, limit: int = 8, _scope: tuple[str, list] | None = None) -> dict:
    where, args = [], []
    if _scope:                       # role scope (doctor: authorised patients only); never settable by the model
        where.append(_scope[0])
        args += list(_scope[1])
    if name:
        for part in name.strip().split()[:2]:
            where.append("(p.first_name LIKE ? OR p.last_name LIKE ?)")
            args += [f"{part}%", f"{part}%"]
    if city:
        where.append("p.city LIKE ?")
        args.append(f"%{city}%")
    if status:
        where.append("p.patient_status LIKE ?")
        args.append(f"{status}%")
    if min_age is not None:
        where.append("CAST(p.age AS INT) >= ?")
        args.append(int(min_age))
    if max_age is not None:
        where.append("CAST(p.age AS INT) <= ?")
        args.append(int(max_age))
    join = ""
    if condition:
        join = """JOIN (SELECT DISTINCT m.user_id FROM medical_history m JOIN diagnoses d ON d."ICD-10_code"=m.diagnosis_code
                        WHERE d.disease_name LIKE ? OR m.diagnosis_code LIKE ?) c ON c.user_id = p.user_id"""
        args = [f"%{condition}%", f"%{condition}%"] + args
    sql_where = ("WHERE " + " AND ".join(where)) if where else ""
    total = q1(f"SELECT COUNT(*) FROM patient_index p {join} {sql_where}", tuple(args))
    rows = q(f"""SELECT p.user_id, p.first_name || ' ' || p.last_name AS name, p.age, p.gender, p.city, p.patient_status, p.registration_date
                 FROM patient_index p {join} {sql_where} ORDER BY p.user_id LIMIT ?""", tuple(args) + (min(int(limit or 8), 20),))
    return {"total_matches": total, "showing": len(rows), "patients": rows}


def patient_summary(patient_id: str) -> dict:
    pid = norm_pid(patient_id)
    p = _patient(pid) if pid else None
    if not p:
        return _not_found(patient_id)
    dn = _doc_names()
    conds = _conditions(pid)
    visits = q1("SELECT COUNT(*) FROM medical_history WHERE user_id=?", (pid,))
    last = q("SELECT visit_date, visit_type, department, diagnosis, condition_status FROM medical_history WHERE user_id=? ORDER BY visit_date DESC LIMIT 1", (pid,))
    meds = q("SELECT medication_name, strength, frequency, reason_for_prescription, start_date FROM medications WHERE user_id=? AND medication_status='Active'", (pid,))
    allergies = q("SELECT allergen, reaction, severity, current_status FROM patient_allergies WHERE user_id=?", (pid,))
    death = q("SELECT date_of_death, age_at_death, primary_cause, death_type, place_of_death FROM mortality_records WHERE user_id=?", (pid,))
    active = [c["diagnosis"] for c in conds if c["type"] == "Chronic" and not str(c["latest_status"]).startswith(("Resolved", "Fatal")) and p["patient_status"] != "Deceased"]
    return {
        "patient_id": pid, "name": f"{p['first_name']} {p['last_name']}", "gender": p["gender"], "date_of_birth": p["date_of_birth"],
        "age": p["age"] + (" (age at death)" if p["patient_status"] == "Deceased" else ""), "blood_group": p["blood_group"], "city": f"{p['city']}, {p['state']}",
        "preferred_language": p["preferred_language"], "status": p["patient_status"], "registered_on": p["registration_date"],
        "primary_doctor": dn.get(p["primary_doctor_id"], p["primary_doctor_id"]), "insurance": p["insurance_provider"],
        "total_visits": visits, "admissions": q1("SELECT COUNT(*) FROM admissions WHERE user_id=?", (pid,)),
        "operations": q1("SELECT COUNT(*) FROM surgeries WHERE user_id=?", (pid,)),
        "last_visit": last[0] if last else None,
        "chronic_conditions": [f"{c['diagnosis']} (since {c['first_recorded'][:4]}, {c['latest_status']})" for c in conds if c["type"] == "Chronic"],
        "currently_active_conditions": active,
        "other_past_illnesses": [f"{c['diagnosis']} ({c['first_recorded'][:4]})" for c in conds if c["type"] != "Chronic"][-10:],
        "current_medications": [f"{m['medication_name']} {m['strength']}, {m['frequency']} - for {m['reason_for_prescription']}" for m in meds],
        "allergies": [f"{a['allergen']} ({a['reaction']}, {a['severity']}, {a['current_status']})" for a in allergies] or ["No allergy in the verified records"],
        "death": death[0] if death else None,
        **_portal_extras(pid),
    }


def _portal_extras(pid: str) -> dict:
    """Patient-reported intake (unverified) and portal consultations / appointments recorded after the dataset was generated."""
    from . import store
    out: dict[str, Any] = {}
    it = store.row("SELECT reported, registered_at FROM patient_intake WHERE patient_id=?", (pid,))
    if it:
        rep = {k: v for k, v in json.loads(it["reported"] or "{}").items() if v}
        if rep:
            out["patient_reported_at_registration_UNVERIFIED"] = rep
    cons = store.rows("SELECT created_at, diagnoses, prescriptions FROM consultations WHERE patient_id=? ORDER BY created_at DESC LIMIT 5", (pid,))
    if cons:
        out["portal_consultations"] = [{"date": c["created_at"][:10], "diagnoses": [d["name"] for d in json.loads(c["diagnoses"] or "[]")],
                                        "prescriptions": [m["medication_name"] for m in json.loads(c["prescriptions"] or "[]")]} for c in cons]
    ap = store.rows("SELECT appointment_id, appt_date, appt_time, doctor_name, status FROM appointments WHERE patient_id=? AND appt_date >= date('now','localtime') "
                    "AND status IN ('Pending Confirmation','Confirmed') ORDER BY appt_date LIMIT 3", (pid,))
    if ap:
        out["upcoming_appointments"] = ap
    return out


SECTIONS = ["visits", "diagnoses", "medications", "labs", "surgeries", "admissions", "allergies", "family_history", "vaccinations", "imaging",
            "procedures", "referrals", "insurance_claims", "death", "family_members"]


def patient_details(patient_id: str, section: str, filter: str | None = None, limit: int = 12) -> dict:  # noqa: A002
    pid = norm_pid(patient_id)
    p = _patient(pid) if pid else None
    if not p:
        return _not_found(patient_id)
    sec = (section or "").lower().strip()
    lim = min(int(limit or 12), 40)
    dn = _doc_names()
    f = (filter or "").strip()
    out: dict[str, Any] = {"patient_id": pid, "name": f"{p['first_name']} {p['last_name']}", "section": sec}
    if sec == "visits":
        args: tuple = (pid,)
        cond = ""
        if f[:4].isdigit():
            cond, args = " AND substr(visit_date,1,4)=?", (pid, f[:4])
        elif f:
            cond, args = " AND (diagnosis LIKE ? OR department LIKE ? OR visit_type LIKE ?)", (pid, f"%{f}%", f"%{f}%", f"%{f}%")
        out["total"] = q1(f"SELECT COUNT(*) FROM medical_history WHERE user_id=?{cond}", args)
        rows = q(f"""SELECT visit_date, visit_type, department, diagnosis, condition_status, doctor_id, chief_complaint FROM medical_history
                    WHERE user_id=?{cond} ORDER BY visit_date DESC LIMIT ?""", args + (lim,))
        for r in rows:
            r["doctor"] = dn.get(r.pop("doctor_id"), "")
        out["most_recent_first"] = rows
        out["first_visit"] = q1("SELECT MIN(visit_date) FROM medical_history WHERE user_id=?", (pid,))
    elif sec == "diagnoses":
        out["conditions"] = _conditions(pid)
    elif sec == "medications":
        st = {"current": "Active", "active": "Active", "discontinued": "Discontinued", "changed": "Changed", "completed": "Completed", "past": "Completed"}.get(f.lower())
        where = "AND medication_status=?" if st else ""
        args = (pid, st) if st else (pid,)
        rows = q(f"""SELECT medication_name, strength, frequency, start_date, end_date, medication_status, status_reason, reason_for_prescription,
                    prescribed_by_doctor_id FROM medications WHERE user_id=? {where} ORDER BY start_date DESC LIMIT ?""", args + (lim,))
        for r in rows:
            r["prescribed_by"] = dn.get(r.pop("prescribed_by_doctor_id"), "")
        out["counts_by_status"] = {r["medication_status"]: r["n"] for r in q("SELECT medication_status, COUNT(*) n FROM medications WHERE user_id=? GROUP BY 1", (pid,))}
        out["prescriptions_most_recent_first"] = rows
    elif sec == "labs":
        if f:
            rows = q("""SELECT test_date, parameter, result_value, unit, abnormal_flag, interpretation FROM lab_reports
                        WHERE user_id=? AND (parameter LIKE ? OR test_name LIKE ? OR test_code LIKE ?) ORDER BY test_date""",
                     (pid, f"%{f}%", f"%{f}%", f"%{f}%"))
            out["trend_oldest_first"] = rows[-lim * 2:]
            out["results_found"] = len(rows)
        else:
            out["tests_done"] = q("SELECT test_name, COUNT(DISTINCT test_date) times, MAX(test_date) latest FROM lab_reports WHERE user_id=? GROUP BY test_name ORDER BY latest DESC", (pid,))[:20]
            out["latest_abnormal_results"] = q("""SELECT test_date, parameter, result_value, unit, interpretation FROM lab_reports
                                                  WHERE user_id=? AND abnormal_flag NOT IN ('N') ORDER BY test_date DESC LIMIT ?""", (pid, lim))
    elif sec == "surgeries":
        rows = q("""SELECT surgery_date, surgery_name, reason_for_surgery, priority, surgeon_id, anesthesia_type, operation_theatre_id, start_time, end_time,
                    complications, recovery_status FROM surgeries WHERE user_id=? ORDER BY surgery_date""", (pid,))
        for r in rows:
            r["surgeon"] = dn.get(r.pop("surgeon_id"), "")
        out["operations"] = rows
    elif sec == "admissions":
        out["admissions"] = q("""SELECT admission_date, discharge_date, admission_type, diagnosis, department, icu_stay, icu_days, length_of_stay_days,
                                 discharge_condition, admission_status, treatment_summary FROM admissions WHERE user_id=? ORDER BY admission_date""", (pid,))
    elif sec == "allergies":
        out["allergies"] = q("SELECT allergen, allergy_type, reaction, severity, diagnosis_date, current_status FROM patient_allergies WHERE user_id=?", (pid,)) or "No known allergies"
    elif sec == "family_history":
        out["family_history"] = q("SELECT relationship, condition, age_at_diagnosis, notes FROM family_history WHERE user_id=?", (pid,)) or "None reported"
    elif sec == "family_members":
        out["registered_family_members"] = q("""SELECT r.relationship, r.related_user_id, p.first_name || ' ' || p.last_name name, p.patient_status
                                                FROM patient_relationships r JOIN patient_index p ON p.user_id=r.related_user_id WHERE r.user_id=?""", (pid,)) or "None registered"
    elif sec == "vaccinations":
        out["vaccinations"] = q("SELECT vaccination_date, vaccine_name, dose, source FROM vaccination_records WHERE user_id=? ORDER BY vaccination_date", (pid,))[:40]
    elif sec == "imaging":
        out["imaging"] = q("SELECT study_date, study_name, impression FROM imaging_reports WHERE user_id=? ORDER BY study_date DESC LIMIT ?", (pid, lim))
    elif sec == "procedures":
        out["procedures"] = q("SELECT procedure_date, procedure_name, outcome FROM patient_procedures WHERE user_id=? ORDER BY procedure_date DESC LIMIT ?", (pid, lim))
    elif sec == "referrals":
        out["referrals"] = q("SELECT referral_date, from_department, to_department, reason, referral_status FROM referrals WHERE user_id=?", (pid,))
    elif sec == "insurance_claims":
        out["claims"] = q("SELECT claim_date, insurance_provider, claimed_amount, approved_amount, claim_status, rejection_reason FROM insurance_claims WHERE user_id=?", (pid,))
    elif sec == "death":
        d = q("SELECT * FROM mortality_records WHERE user_id=?", (pid,))
        out["death"] = d[0] if d else f"Patient is not deceased (status: {p['patient_status']})"
    else:
        out["error"] = f"Unknown section '{section}'. Use one of: {', '.join(SECTIONS)}"
    return out


DAYS = {"mon": "Mon", "tue": "Tue", "wed": "Wed", "thu": "Thu", "fri": "Fri", "sat": "Sat", "sun": "Sun",
        "monday": "Mon", "tuesday": "Tue", "wednesday": "Wed", "thursday": "Thu", "friday": "Fri", "saturday": "Sat", "sunday": "Sun"}


def doctor_lookup(name: str | None = None, department: str | None = None, day: str | None = None, surgeons_only: bool = False,
                  include_former: bool = False) -> dict:
    where, args = [], []
    if not include_former:
        where.append("doctor_status IN ('Active','On Leave')")
    if name:
        where.append("doctor_name LIKE ?")
        args.append(f"%{name.replace('Dr.', '').replace('Dr ', '').strip()}%")
    if department:
        where.append("(department LIKE ? OR specialization LIKE ?)")
        args += [f"%{department}%", f"%{department}%"]
    d = DAYS.get((day or "").strip().lower()[:9]) or DAYS.get((day or "").strip().lower()[:3])
    if surgeons_only:
        where.append("performs_surgery='Yes'")
        if d:
            where.append("operation_days LIKE ?")
            args.append(f"%{d}%")
    elif d:
        where.append("availability_days LIKE ?")
        args.append(f"%{d}%")
    rows = q(f"""SELECT doctor_id, doctor_name, specialization, department, consultation_fee, availability_days, consultation_start_time,
                 consultation_end_time, evening_consultation, operation_days, operation_start_time, operation_end_time, emergency_availability,
                 doctor_status, experience_years FROM doctors {('WHERE ' + ' AND '.join(where)) if where else ''} ORDER BY department, doctor_name""", tuple(args))
    return {"count": len(rows), "doctors": rows[:25], "note": "Consultation fee in INR. Times are 24-hour." + (" Showing first 25." if len(rows) > 25 else "")}


def operation_schedule(date_from: str | None = None, date_to: str | None = None, doctor: str | None = None, status: str | None = None,
                       theatre: str | None = None, patient_id: str | None = None, limit: int = 15) -> dict:
    where, args = [], []
    if date_from:
        where.append("operation_date >= ?")
        args.append(date_from[:10])
    if date_to:
        where.append("operation_date <= ?")
        args.append(date_to[:10])
    if doctor:
        where.append("(doctor_name LIKE ? OR specialization LIKE ? OR doctor_id = ?)")
        args += [f"%{doctor}%", f"%{doctor}%", doctor]
    if status:
        where.append("schedule_status LIKE ?")
        args.append(f"%{status}%")
    if theatre:
        where.append("operation_theatre_id LIKE ?")
        args.append(f"%{theatre}%")
    if patient_id:
        where.append("user_id = ?")
        args.append(norm_pid(patient_id) or "")
    w = ("WHERE " + " AND ".join(where)) if where else ""
    total = q1(f"SELECT COUNT(*) FROM operation_schedule {w}", tuple(args))
    by_status = {r["schedule_status"]: r["n"] for r in q(f"SELECT schedule_status, COUNT(*) n FROM operation_schedule {w} GROUP BY 1", tuple(args))}
    rows = q(f"""SELECT operation_date, operation_start_time, operation_end_time, operation_type, doctor_name, operation_theatre_id, schedule_status,
                 priority, user_id, remarks FROM operation_schedule {w} ORDER BY operation_date, operation_start_time LIMIT ?""",
             tuple(args) + (min(int(limit or 15), 30),))
    return {"reference_date_today": REFERENCE_DATE, "total": total, "by_status": by_status, "entries": rows,
            "theatre_weekly_allocation": {k: v["weekly_allocation"] for k, v in policies()["general_information"]["operation_theatres"].items()} if theatre or not rows else None}


POLICY_TOPICS = {
    "visiting": ("general_information", "visiting_hours"), "hours": ("general_information", "operating_hours"), "contact": ("general_information", "contact"),
    "address": ("general_information", "address"), "departments": ("general_information", "departments"), "beds": ("general_information", "beds"),
    "theatre": ("general_information", "operation_theatres"), "registration": ("patient_registration", None), "appointment": ("appointment_rules", None),
    "fee": ("fees", None), "charge": ("fees", None), "cost": ("fees", None), "price": ("fees", None), "surgery": ("operation_and_surgery_rules", None),
    "operation": ("operation_and_surgery_rules", None), "rights": ("patient_rights_and_responsibilities", None), "privacy": ("patient_rights_and_responsibilities", None),
    "complaint": ("patient_rights_and_responsibilities", None), "record": ("patient_rights_and_responsibilities", None), "insurance": ("insurance_and_billing", None),
    "billing": ("insurance_and_billing", None), "payment": ("insurance_and_billing", None), "refund": ("insurance_and_billing", None),
    "emergency": ("emergency_policies", None), "ambulance": ("emergency_policies", None),
}


def hospital_policy(topic: str) -> dict:
    pol = policies()
    t = (topic or "").lower()
    for kw, (sec, sub) in POLICY_TOPICS.items():
        if kw in t:
            data = pol[sec] if sub is None else pol[sec][sub]
            if sec == "fees" and any(k in t for k in ("ward", "room", "icu", "bed")):
                data = {"room_charges_per_day": pol["fees"]["room_charges_per_day"], "nursing_charges_per_day": pol["fees"]["nursing_charges_per_day"]}
            elif sec == "fees" and any(k in t for k in ("lab", "test")):
                data = pol["fees"]["laboratory_charges"]
            elif sec == "fees" and any(k in t for k in ("scan", "mri", "ct", "x-ray", "xray", "ultrasound", "imaging")):
                data = pol["fees"]["imaging_charges"]
            elif sec == "fees" and any(k in t for k in ("surgery", "operation", "package")):
                data = pol["fees"]["surgery_package_charges"]
            elif sec == "fees":
                data = {k: v for k, v in pol["fees"].items() if k not in ("laboratory_charges", "surgery_package_charges", "imaging_charges")}
            return {"topic": topic, "section": sec + (f".{sub}" if sub else ""), "data": data, "disclaimer": pol["disclaimer"]}
    return {"topic": topic, "available_topics": sorted(set(POLICY_TOPICS)), "hospital_name": pol["general_information"]["hospital_name"]}


def vaccination_stats(vaccine: str | None = None, source: str | None = None) -> dict:
    """Doses and patients per vaccine; patients who completed Dose 1 AND Dose 2 (and Dose 3 / booster where relevant)."""
    where, args = [], []
    if vaccine:
        where.append("vaccine_name LIKE ?")
        args.append(f"%{vaccine}%")
    if source:
        where.append("source LIKE ?")
        args.append("Hospital%" if source.lower().startswith(("hosp", "here", "our")) else "External%")
    w = ("WHERE " + " AND ".join(where)) if where else ""
    vaccines = q(f"""SELECT vaccine_name, COUNT(*) doses, COUNT(DISTINCT user_id) patients FROM vaccination_records {w}
                     GROUP BY vaccine_name ORDER BY doses DESC""", tuple(args))
    out = []
    for v in vaccines[:20]:
        a = (v["vaccine_name"],) + tuple(args)
        doses = {r["dose"]: r["patients"] for r in q(f"""SELECT dose, COUNT(DISTINCT user_id) patients FROM vaccination_records
                                                         WHERE vaccine_name=? {('AND ' + ' AND '.join(where)) if where else ''} GROUP BY dose""", a)}

        def both(*labels):
            sub = " INTERSECT ".join([f"SELECT user_id FROM vaccination_records WHERE vaccine_name=? AND dose=? {('AND ' + ' AND '.join(where)) if where else ''}"] * len(labels))
            params = []
            for lb in labels:
                params += [v["vaccine_name"], lb] + args
            return q1(f"SELECT COUNT(*) FROM ({sub})", tuple(params))
        row = dict(vaccine=v["vaccine_name"], total_doses=v["doses"], patients_vaccinated=v["patients"], patients_by_dose=doses)
        if "Dose 1" in doses and "Dose 2" in doses:
            row["patients_with_both_dose_1_and_dose_2"] = both("Dose 1", "Dose 2")
        if "Dose 3" in doses:
            row["patients_with_all_three_doses"] = both("Dose 1", "Dose 2", "Dose 3")
        boost = [d for d in doses if "booster" in d.lower()]
        if boost and "Dose 2" in doses:
            row["patients_with_dose_2_and_booster"] = both("Dose 2", boost[0])
        out.append(row)
    return {"filter": {"vaccine": vaccine, "source": source}, "vaccines": out,
            "total_vaccination_records": q1(f"SELECT COUNT(*) FROM vaccination_records {w}", tuple(args)),
            "by_source": {r["source"]: r["n"] for r in q(f"SELECT source, COUNT(*) n FROM vaccination_records {w} GROUP BY source", tuple(args))},
            "note": "COVID-19 doses were given at the hospital in 2021-2022. Childhood doses marked 'External' were verified from immunisation cards."}


def department_info(department: str | None = None) -> dict:
    """All departments (or one) with doctors, specialties, OPD days, visit/admission volumes."""
    gi = policies()["general_information"]
    depts = q("""SELECT department, COUNT(*) doctors, SUM(doctor_status='Active') active, GROUP_CONCAT(DISTINCT specialization) specialties
                 FROM doctors WHERE doctor_status IN ('Active','On Leave') GROUP BY department ORDER BY department""")
    vol = {r["department"]: r for r in q("""SELECT department, COUNT(*) visits, COUNT(DISTINCT user_id) patients FROM medical_history GROUP BY department""")}
    adm = {r["department"]: r["n"] for r in q("SELECT department, COUNT(*) n FROM admissions GROUP BY department")}
    if department:
        depts = [d for d in depts if department.lower()[:5] in d["department"].lower() or department.lower()[:5] in (d["specialties"] or "").lower()]
    rows = []
    for d in depts:
        v = vol.get(d["department"], {})
        rows.append(dict(department=d["department"], current_doctors=d["doctors"], specialties=d["specialties"],
                         total_visits=v.get("visits", 0), patients_seen=v.get("patients", 0), admissions=adm.get(d["department"], 0)))
    out = {"hospital": gi["hospital_name"], "department_count": len(gi["departments"]), "departments": rows,
           "beds": gi["beds"], "opd_hours": gi["operating_hours"]}
    if department and len(rows) == 1:
        out["doctors"] = q("""SELECT doctor_name, specialization, consultation_fee, availability_days, consultation_start_time, consultation_end_time,
                              operation_days, doctor_status FROM doctors WHERE department=? AND doctor_status IN ('Active','On Leave')""", (rows[0]["department"],))
    return out


# ---------------------------------------------------------------- general read-only analytics
SQL_HINTS = """All columns are TEXT: use CAST(x AS INTEGER/REAL) for numbers; dates are 'YYYY-MM-DD' (use substr(date,1,4) for year).
Key values: patient_index.patient_status in (Active, Inactive, Deceased); gender in (Male, Female, Other); age = years on 2026-11-25 (age at death if deceased).
medical_history: one row per visit; diagnosis_category in (Cardiovascular, Endocrine, Respiratory, Gastrointestinal, Neurological, Infectious,
Musculoskeletal, Injury, Renal, Oncology, Mental Health, Dermatology, Ophthalmology, ENT, Obstetric, Pediatric, Hematology, Autoimmune, Preventive);
condition_status e.g. Newly diagnosed, Controlled, Uncontrolled, Resolved, Fatal. Count patients with COUNT(DISTINCT user_id).
medications.medication_status in (Active, Completed, Discontinued, Changed). lab_reports: one row per parameter (e.g. parameter='HbA1c', result_value numeric text),
abnormal_flag in (N, H, L, HH, LL, B, A). admissions.icu_stay in (Yes, No). surgeries.priority in (Elective, Emergency).
operation_schedule.schedule_status in (Completed, Scheduled, Cancelled, Rescheduled, Emergency Slot (Reserved)); record_type in (Historical, Future).
vaccination_records: vaccine_name e.g. 'COVID-19 vaccine', 'BCG', 'OPV', 'Pentavalent (DPT-HepB-Hib)', 'Measles-Rubella (MR)', 'Influenza (inactivated)';
dose e.g. 'Dose 1', 'Dose 2', 'Dose 3', 'Booster', 'Precaution (booster) dose'; source 'Hospital immunisation clinic' or 'External - ...'.
mortality_records.death_type in (In-hospital death, Brought dead to Emergency Department, Reported (out-of-hospital) death).
insurance_claims.claim_status in (Approved, Partially Approved, Rejected, Pending). doctors.doctor_status in (Active, On Leave, Retired, Resigned)."""


def _cols(t: str) -> list[str]:
    """Column names of a table as stored in the DB (CSV header when all columns are kept)."""
    if TABLES[t] is not None:
        return TABLES[t]
    try:
        with open(KDIR / f"{t}.csv", encoding="utf-8") as fh:
            return [c.strip() for c in fh.readline().split(",")]
    except OSError:
        return []


def run_sql(query: str) -> dict:
    """Read-only SELECT over the hospital database for any statistic the other tools do not cover."""
    sql = (query or "").strip().rstrip(";").strip()
    if not re.match(r"(?is)^(select|with)\b", sql) or ";" in sql:
        return {"error": "Only a single read-only SELECT (or WITH ... SELECT) statement is allowed."}
    if re.search(r"(?i)\b(insert|update|delete|drop|alter|create|attach|pragma|replace|vacuum)\b", sql):
        return {"error": "Only read-only queries are allowed."}
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    deadline = time.time() + 4.0
    con.set_progress_handler(lambda: 1 if time.time() > deadline else 0, 20000)
    try:
        cur = con.execute(sql)
        rows = [dict(r) for r in cur.fetchmany(51)]
    except sqlite3.OperationalError as e:
        msg = str(e)
        if "interrupted" in msg:
            msg = "Query took too long (over 4 s); add filters or aggregate."
        return {"error": f"SQL error: {msg}", "hint": "Check table/column names in the tool description and retry once."}
    finally:
        con.close()
    return {"rows": rows[:50], "row_count_shown": min(len(rows), 50), "truncated": len(rows) > 50, "sql": sql}


# ---------------------------------------------------------------- Gemini declarations
S, O, I, B = "STRING", "OBJECT", "INTEGER", "BOOLEAN"


def _p(t, d, **kw):
    return {"type": t, "description": d, **kw}


DECLARATIONS = [
    {"name": "hospital_overview", "description": "Hospital-wide statistics: total patients (active/inactive/deceased), total visits, admissions, operations, deaths, doctors. "
                                                  "Optional: a year (visits, new registrations, admissions, deaths that year) and/or a condition (how many patients ever diagnosed).",
     "parameters": {"type": O, "properties": {"year": _p(S, "Four-digit year, e.g. 2024."), "condition": _p(S, "Disease name or ICD-10 code, e.g. 'diabetes', 'dengue', 'I10'.")}}},
    {"name": "find_patients", "description": "Search patients by name, city, diagnosis, status or age range. Returns matching patient IDs. Use when the user gives a name instead of an ID.",
     "parameters": {"type": O, "properties": {"name": _p(S, "First and/or last name."), "city": _p(S, "City."), "condition": _p(S, "Diagnosis name or ICD-10 code."),
                                              "status": _p(S, "Active, Inactive or Deceased."), "min_age": _p(I, "Minimum age."), "max_age": _p(I, "Maximum age."),
                                              "limit": _p(I, "Max patients to return (default 8).")}}},
    {"name": "patient_summary", "description": "One-call summary of a patient: demographics, status, visits count, chronic and active conditions, current medicines, allergies, last visit, death details.",
     "parameters": {"type": O, "properties": {"patient_id": _p(S, "Patient ID like PAT000018. Spoken forms like 'patient 18' are accepted.")}, "required": ["patient_id"]}},
    {"name": "patient_details", "description": "Detailed records for one patient. Sections: visits, diagnoses, medications, labs, surgeries, admissions, allergies, family_history, "
                                                "family_members, vaccinations, imaging, procedures, referrals, insurance_claims, death.",
     "parameters": {"type": O, "properties": {
         "patient_id": _p(S, "Patient ID like PAT000018."), "section": _p(S, "Which records.", enum=SECTIONS),
         "filter": _p(S, "Optional: for labs a test/parameter (e.g. 'HbA1c', 'creatinine', 'platelet'); for visits a year or diagnosis; for medications 'current', 'discontinued' or 'completed'."),
         "limit": _p(I, "Max rows (default 12).")}, "required": ["patient_id", "section"]}},
    {"name": "doctor_lookup", "description": "Find doctors by name, department/specialty or day; returns consultation fee, OPD days and timings, operation days and timings, emergency availability.",
     "parameters": {"type": O, "properties": {"name": _p(S, "Doctor name."), "department": _p(S, "Department or specialty, e.g. 'Cardiology', 'orthopaedic'."),
                                              "day": _p(S, "Weekday, e.g. 'Monday'."), "surgeons_only": _p(B, "True to list only doctors who operate (day then filters operation days)."),
                                              "include_former": _p(B, "Include retired/resigned doctors.")}}},
    {"name": "operation_schedule", "description": "Operation-theatre timetable (historical and future). Filter by date range, doctor/specialty, status "
                                                   "(Completed, Scheduled, Cancelled, Rescheduled, Emergency Slot), theatre (OT-1..OT-5, CATH-1, OT-E) or patient. Today is 2026-11-25.",
     "parameters": {"type": O, "properties": {"date_from": _p(S, "YYYY-MM-DD"), "date_to": _p(S, "YYYY-MM-DD"), "doctor": _p(S, "Doctor name or specialty."),
                                              "status": _p(S, "Schedule status."), "theatre": _p(S, "Theatre ID."), "patient_id": _p(S, "Patient ID."), "limit": _p(I, "Max rows.")}}},
    {"name": "hospital_policy", "description": "Hospital information and rules: visiting hours, contacts, registration, appointments, fees/charges (consultation, ward, ICU, lab, scans, surgery), "
                                               "surgery rules, patient rights, insurance/billing, emergency policies, operation theatres.",
     "parameters": {"type": O, "properties": {"topic": _p(S, "What the user asked about, e.g. 'visiting hours', 'ICU charges', 'surgery requirements'.")}, "required": ["topic"]}},
]
DECLARATIONS += [
    {"name": "vaccination_stats", "description": "Vaccination statistics: doses and patients per vaccine, patients per dose, and how many patients completed BOTH dose 1 and dose 2 "
                                                 "(also all three doses / booster). Optional filter by vaccine (e.g. 'COVID', 'polio', 'measles') and source ('hospital' or 'external').",
     "parameters": {"type": O, "properties": {"vaccine": _p(S, "Vaccine name fragment, e.g. 'COVID-19', 'OPV', 'Rotavirus', 'Influenza'."),
                                              "source": _p(S, "'hospital' (given here) or 'external' (from immunisation cards).")}}},
    {"name": "department_info", "description": "Which departments the hospital has, with number of doctors, specialties, total visits, patients seen and admissions per department, "
                                               "beds and OPD hours. Give a department name to also get its doctors.",
     "parameters": {"type": O, "properties": {"department": _p(S, "Optional department, e.g. 'Cardiology', 'Pediatrics'.")}}},
    {"name": "run_sql", "description": "Read-only SQLite SELECT over the hospital database for ANY count, ranking, comparison or trend the other tools do not answer "
                                       "(e.g. patients by age group, top diagnoses per year, ICU admissions by department, average length of stay). Return aggregates, not raw dumps. "
                                       "Tables: " + "; ".join(f"{t}({', '.join(_cols(t))})" for t in TABLES) + ". " + SQL_HINTS,
     "parameters": {"type": O, "properties": {"query": _p(S, "One SQLite SELECT statement.")}, "required": ["query"]}},
]
_DOCTOR_FIELDS = {
    "doctor_name": _p(S, "Full name, e.g. 'Rahul Sharma' (the 'Dr.' prefix is added automatically)."),
    "gender": _p(S, "Male, Female or Other."), "specialization": _p(S, "e.g. 'Interventional Cardiologist'."),
    "department": _p(S, "Hospital department, e.g. Cardiology, Orthopedics, Pediatrics."), "qualification": _p(S, "e.g. 'MBBS, MD (Medicine), DM (Cardiology)'."),
    "experience_years": _p(I, "Years of experience (0-60)."), "consultation_fee": _p(I, "OPD consultation fee in INR."),
    "operation_fee_range": _p(S, "e.g. '₹50,000 - ₹1,50,000' (surgeons only)."), "availability_days": _p(S, "OPD days, e.g. 'Mon, Wed, Fri' or 'Mon-Sat'."),
    "consultation_start_time": _p(S, "OPD start, 24-hour HH:MM."), "consultation_end_time": _p(S, "OPD end, 24-hour HH:MM."),
    "evening_consultation": _p(S, "Optional evening OPD, e.g. '17:00-19:00'."), "operation_days": _p(S, "Operating days (surgeons), e.g. 'Tue, Thu'."),
    "operation_start_time": _p(S, "Operation start HH:MM."), "operation_end_time": _p(S, "Operation end HH:MM."),
    "emergency_availability": _p(S, "'Yes - 24x7 (shift-based)', 'On-call for emergencies' or 'No'."),
    "doctor_status": _p(S, "Active, On Leave, Inactive, Retired or Resigned."),
}
DECLARATIONS += [
    {"name": "propose_add_doctor", "description": "PREPARE (never execute) adding a new doctor. Pass every detail the user gave. The server validates; if fields are missing "
                                                  "it returns missing_fields - ask the user for them and call again. When it returns an action_id, a confirmation card is shown "
                                                  "on screen; tell the user to review it and click 'Confirm' (a spoken yes does NOT execute it).",
     "parameters": {"type": O, "properties": dict(_DOCTOR_FIELDS)}},
    {"name": "propose_update_doctor", "description": "PREPARE (never execute) a change to an existing doctor (fee, timings, status, department...). Identify the doctor by ID or name; "
                                                     "if several match, ask the user which one. The server shows old vs new values on a confirmation card that the user must click.",
     "parameters": {"type": O, "properties": {"doctor": _p(S, "Doctor ID (DOC0012) or name."), **_DOCTOR_FIELDS}, "required": ["doctor"]}},
    {"name": "propose_remove_doctor", "description": "PREPARE (never execute) removing a doctor. The server checks historical references: doctors with any patient/visit/"
                                                     "prescription/surgery history can only be DEACTIVATED (status Inactive); only doctors with no references can be deleted. "
                                                     "Explain the impact shown in the result and ask the user to click Confirm on the card.",
     "parameters": {"type": O, "properties": {"doctor": _p(S, "Doctor ID or name."), "mode": _p(S, "auto (default), deactivate or delete.")}, "required": ["doctor"]}},
    {"name": "hospital_analytics", "description": "Hospital analytics with charts (also drawn on screen): sections demographics, registrations, diseases, departments, doctors, visits, "
                                                  "admissions, surgeries, labs, mortality, medications, finance. Optional date range and filters. Use for trends, distributions and "
                                                  "breakdowns; returns KPIs and chart data with metric definitions.",
     "parameters": {"type": O, "properties": {"section": _p(S, "Analytics section.", enum=["demographics", "registrations", "diseases", "departments", "doctors", "visits",
                                                                                          "admissions", "surgeries", "labs", "mortality", "medications", "finance"]),
                                              "date_from": _p(S, "YYYY-MM-DD"), "date_to": _p(S, "YYYY-MM-DD"), "department": _p(S, "Department filter."),
                                              "gender": _p(S, "Male, Female or Other."), "grain": _p(S, "day, month or year for trend charts.")}, "required": ["section"]}},
]
TOOL_NAMES = {d["name"] for d in DECLARATIONS}
_FUNCS = {"hospital_overview": hospital_overview, "find_patients": find_patients, "patient_summary": patient_summary, "patient_details": patient_details,
          "doctor_lookup": doctor_lookup, "operation_schedule": operation_schedule, "hospital_policy": hospital_policy,
          "vaccination_stats": vaccination_stats, "department_info": department_info, "run_sql": run_sql}


def _doctor_tool(name: str, args: dict, session_id: str, user: dict | None = None) -> dict:
    from . import doctor_admin as da
    if name == "propose_add_doctor":
        res = da.propose_add(args, origin="chatbot", session_id=session_id, user=user)
    elif name == "propose_update_doctor":
        ref = args.pop("doctor", "")
        res = da.propose_update(ref, args, origin="chatbot", session_id=session_id, user=user)
    else:
        res = da.propose_remove(args.get("doctor", ""), mode=args.get("mode") or "auto", origin="chatbot", session_id=session_id, user=user)
    if res.get("ok"):
        res["instructions"] = ("A confirmation card is now on the user's screen. Summarise it in one or two sentences and ask them to click Confirm or Cancel. "
                               "Do NOT say it is done; it only happens after the click.")
    elif res.get("matches"):
        res["instructions"] = "Several doctors match - ask the user which one (read names and departments)."
    elif res.get("missing_fields") or res.get("errors"):
        res["instructions"] = "Ask the user for the missing or invalid details, then call the tool again with all details."
    return res


def _analytics_tool(args: dict) -> dict:
    from . import analytics
    section = args.pop("section", "")
    try:
        r = analytics.section(section, {k: v for k, v in args.items() if v})
    except KeyError:
        return {"error": f"Unknown analytics section '{section}'."}
    charts = []
    for c in r["charts"]:
        if c["type"] == "table" or len(charts) >= 3:
            continue
        charts.append({**c, "labels": c["labels"][:15], "datasets": [{**d, "data": d["data"][:15]} for d in c["datasets"][:3]]})
    return {"section": section, "filters": r["filters"], "kpis": r["kpis"], "charts": charts, "note": r["note"],
            "source": f"server/analytics.py:{section} over data/hospital.db (built from data/knowledge CSVs)"}


DOCTOR_TOOLS = {"patient_summary", "patient_details", "find_patients", "doctor_lookup", "hospital_policy", "department_info", "my_schedule"}
MY_SCHEDULE = {"name": "my_schedule", "description": "The signed-in doctor's own appointments (portal bookings) for a date or date range, with patient, time, "
                                                    "reason and status. Defaults to today.",
               "parameters": {"type": O, "properties": {"date_from": _p(S, "YYYY-MM-DD (default today)."), "date_to": _p(S, "YYYY-MM-DD (default = date_from)."),
                                                        "status": _p(S, "Optional status filter, e.g. Confirmed, Patient Arrived, Completed.")}}}


def declarations_for(user: dict | None) -> list[dict]:
    """Tools offered to the model depend on the signed-in role (the server enforces the same rules again in run())."""
    if user and user.get("role") == "doctor":
        return [d for d in DECLARATIONS if d["name"] in DOCTOR_TOOLS] + [MY_SCHEDULE]
    return DECLARATIONS


def _my_schedule(user: dict, date_from: str | None = None, date_to: str | None = None, status: str | None = None) -> dict:
    from datetime import date as _d
    from . import store
    f = date_from or _d.today().isoformat()
    t = date_to or f
    w, a = ["doctor_id=?", "appt_date BETWEEN ? AND ?"], [user.get("doctor_id") or "-", f, t]
    if status:
        w.append("status=?")
        a.append(status)
    rows = store.rows(f"""SELECT appointment_id, patient_id, patient_name, appt_date, appt_time, appointment_type, reason, status FROM appointments
                          WHERE {' AND '.join(w)} ORDER BY appt_date, appt_time""", a)
    return {"doctor_id": user.get("doctor_id"), "from": f, "to": t, "count": len(rows), "appointments": rows[:40]}


def run(name: str, args: dict, session_id: str = "", user: dict | None = None) -> dict:
    st = status()
    if not st["ready"]:
        return {"error": st["error"] or "The hospital database is still being prepared (about 1 minute on first start). Please ask again shortly."}
    args = {k: v for k, v in (args or {}).items() if v not in (None, "") and not str(k).startswith("_")}
    role = (user or {}).get("role", "admin")
    try:
        if role == "doctor":
            from . import access
            if name not in DOCTOR_TOOLS:
                return {"error": "This tool is not available to doctor accounts. Doctors can look up their own patients, schedule, doctors and policies."}
            if name == "my_schedule":
                return _my_schedule(user, **args)
            if name in ("patient_summary", "patient_details"):
                pid = norm_pid(args.get("patient_id"))
                if not pid or not access.can_view_clinical(user, pid):
                    from . import store
                    store.audit("patient.view_clinical", "denied", {"via": "assistant", "patient_id": pid}, user=user, domain="security", target_id=pid or "")
                    return {"error": f"Access denied: {pid or args.get('patient_id')} is not one of your patients (no treating relationship or appointment)."}
            if name == "find_patients":
                return find_patients(**args, _scope=access.doctor_clause(user.get("doctor_id") or "-", "p"))
        elif role != "admin":
            return {"error": "The hospital data assistant is not available for this role."}
        if name in ("propose_add_doctor", "propose_update_doctor", "propose_remove_doctor"):
            return _doctor_tool(name, args, session_id, user)
        if name == "hospital_analytics":
            return _analytics_tool(args)
        return _FUNCS[name](**args)
    except TypeError as e:
        return {"error": f"Bad arguments for {name}: {e}"}


if __name__ == "__main__":
    if "--build" in sys.argv:
        t0 = time.time()
        build_db(verbose=True)
        print(f"Built {DB_PATH} in {time.time() - t0:.0f}s ({DB_PATH.stat().st_size / 1e6:.0f} MB)")
