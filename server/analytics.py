"""Hospital analytics computed from the synthetic records (never hard-coded).

Every section returns a list of chart specs:
  {id, title, type, labels, datasets:[{label, data}], definition, drill?, keys?, unit?}
so the frontend renders charts generically and can export the exact numbers as CSV.
Filters: date_from/date_to (applied to each metric's own date column), department, gender, status, doctor_id.
Results are cached and the cache is cleared after any data mutation.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from . import cache
from .hospital import REFERENCE_DATE, q, q1

AGE_GROUPS = [("0-12 (Children)", 0, 12), ("13-19 (Teenagers)", 13, 19), ("20-35 (Young adults)", 20, 35), ("36-50 (Middle-aged)", 36, 50),
              ("51-65 (Older adults)", 51, 65), ("66+ (Senior citizens)", 66, 200)]
AGE_CASE = "CASE " + " ".join(f"WHEN CAST(p.age AS INTEGER) BETWEEN {lo} AND {hi} THEN '{lab}'" for lab, lo, hi in AGE_GROUPS) + " END"
IPD_TYPES = ("Emergency Admission", "Elective Admission", "Maternity Admission", "Day Care")
VISIT_CLASS = ("CASE WHEN m.visit_type IN ('Emergency Admission','Elective Admission','Maternity Admission','Day Care') THEN 'IPD' "
               "WHEN m.visit_type = 'Emergency' THEN 'Emergency' ELSE 'OPD' END")
VISIT_CLASS_DEF = ("IPD = encounters that created an admission (Emergency/Elective/Maternity admission, Day Care). Emergency = emergency-department "
                   "visits that did not lead to admission. OPD = all other outpatient encounters (consultations, follow-ups, teleconsultations, "
                   "check-ups, antenatal, vaccination, pre-operative).")
SYNTHETIC = "Synthetic dataset - for demonstration only."


def chart(cid, title, ctype, labels, datasets, definition, drill=None, keys=None, unit=None, stacked=False, horizontal=False):
    return {"id": cid, "title": title, "type": ctype, "labels": [str(x) for x in labels], "datasets": datasets, "definition": definition,
            "drill": drill, "keys": keys, "unit": unit, "stacked": stacked, "horizontal": horizontal}


def ds(label, data):
    return {"label": label, "data": [round(x, 2) if isinstance(x, float) else (x or 0) for x in data]}


def kpi(label, value, definition="", fmt="number"):
    return {"label": label, "value": value, "definition": definition, "format": fmt}


# ---------------------------------------------------------------- filters
class F:
    def __init__(self, f: dict):
        self.date_from = (f.get("date_from") or "")[:10] or None
        self.date_to = (f.get("date_to") or "")[:10] or None
        self.department = f.get("department") or None
        self.gender = f.get("gender") or None
        self.status = f.get("status") or None
        self.doctor_id = f.get("doctor_id") or None
        self.grain = f.get("grain") or None

    def dates(self, col: str) -> tuple[list[str], list]:
        w, a = [], []
        if self.date_from:
            w.append(f"{col} >= ?")
            a.append(self.date_from)
        if self.date_to:
            w.append(f"{col} <= ?")
            a.append(self.date_to)
        return w, a

    def patient(self, alias: str = "p") -> tuple[list[str], list]:
        w, a = [], []
        if self.gender:
            w.append(f"{alias}.gender = ?")
            a.append(self.gender)
        if self.status:
            w.append(f"{alias}.patient_status = ?")
            a.append(self.status)
        return w, a

    def needs_patient_join(self) -> bool:
        return bool(self.gender or self.status)

    def auto_grain(self) -> str:
        if self.grain in ("day", "month", "year"):
            return self.grain
        lo = date.fromisoformat(self.date_from) if self.date_from else date(2006, 1, 1)
        hi = date.fromisoformat(self.date_to) if self.date_to else date.fromisoformat(REFERENCE_DATE)
        days = (hi - lo).days
        return "day" if days <= 92 else ("month" if days <= 3 * 366 else "year")

    def describe(self) -> dict:
        return {"date_from": self.date_from or "2006-01-01 (start of records)", "date_to": self.date_to or f"{REFERENCE_DATE} (end of records)",
                "department": self.department or "All", "gender": self.gender or "All", "patient_status": self.status or "All",
                "doctor_id": self.doctor_id or "All"}


def _where(parts: list[str]) -> str:
    return ("WHERE " + " AND ".join(parts)) if parts else ""


def _period(col: str, grain: str) -> str:
    return {"day": f"substr({col},1,10)", "month": f"substr({col},1,7)", "year": f"substr({col},1,4)"}[grain]


def _enc_filter(f: F, alias="m", date_col="visit_date") -> tuple[str, list, str]:
    """WHERE for medical_history-based metrics (+ optional patient join)."""
    w, a = f.dates(f"{alias}.{date_col}")
    if f.department:
        w.append(f"{alias}.department = ?")
        a.append(f.department)
    if f.doctor_id:
        w.append(f"{alias}.doctor_id = ?")
        a.append(f.doctor_id)
    join = ""
    if f.needs_patient_join():
        pw, pa = f.patient()
        w += pw
        a += pa
        join = f"JOIN patient_index p ON p.user_id = {alias}.user_id"
    return _where(w), a, join


def _user_table_filter(f: F, table: str, alias: str, date_col: str | None, doctor_col: str | None = None, dept_via_encounter: bool = False):
    w, a = f.dates(f"{alias}.{date_col}") if date_col else ([], [])
    joins = []
    if f.needs_patient_join():
        joins.append(f"JOIN patient_index p ON p.user_id = {alias}.user_id")
        pw, pa = f.patient()
        w += pw
        a += pa
    if f.department and dept_via_encounter:
        joins.append(f"JOIN medical_history me ON me.encounter_id = {alias}.encounter_id")
        w.append("me.department = ?")
        a.append(f.department)
    if f.doctor_id and doctor_col:
        w.append(f"{alias}.{doctor_col} = ?")
        a.append(f.doctor_id)
    return f"FROM {table} {alias} {' '.join(joins)} {_where(w)}", a


def _seen_patients_sql(f: F) -> tuple[str, list]:
    """Patients in scope: all registered (no date/department filter) or those with >=1 encounter matching the filters."""
    pw, pa = f.patient()
    if not (f.date_from or f.date_to or f.department or f.doctor_id):
        return f"SELECT p.* FROM patient_index p {_where(pw)}", pa
    w, a = f.dates("m.visit_date")
    if f.department:
        w.append("m.department = ?")
        a.append(f.department)
    if f.doctor_id:
        w.append("m.doctor_id = ?")
        a.append(f.doctor_id)
    sub = f"SELECT DISTINCT m.user_id FROM medical_history m {_where(w)}"
    return f"SELECT p.* FROM patient_index p WHERE p.user_id IN ({sub}) {'AND ' + ' AND '.join(pw) if pw else ''}", a + pa


def _pairs(rows, k="k", v="n"):
    return [r.get(k) for r in rows], [r.get(v) for r in rows]


# ---------------------------------------------------------------- sections
def demographics(f: F) -> dict:
    base, a = _seen_patients_sql(f)
    scope = ("All registered patients" if not (f.date_from or f.date_to or f.department or f.doctor_id)
             else "Patients with at least one encounter matching the date/department/doctor filters") + "; counted once per patient (unique patient IDs)."
    total = q1(f"SELECT COUNT(*) FROM ({base})", tuple(a))

    def grp(col, order="n DESC", limit=None):
        return q(f"SELECT {col} k, COUNT(*) n FROM ({base}) p GROUP BY k ORDER BY {order}{' LIMIT ' + str(limit) if limit else ''}", tuple(a))

    g = grp("p.gender")
    ages = {r["k"]: r["n"] for r in q(f"SELECT {AGE_CASE} k, COUNT(*) n FROM ({base}) p GROUP BY k", tuple(a))}
    st = grp("p.patient_status")
    bg = grp("p.blood_group")
    city = grp("p.city", limit=15)
    state = grp("p.state")
    mar = grp("p.marital_status")
    occ = grp("p.occupation", limit=15)
    lang = grp("p.preferred_language")
    return {"kpis": [kpi("Patients in scope", total, scope)], "charts": [
        chart("gender", "Gender distribution", "doughnut", *_pairs(g)[:1], [ds("Patients", _pairs(g)[1])], scope, drill="gender", keys=_pairs(g)[0]),
        chart("age", "Age groups", "bar", [x[0] for x in AGE_GROUPS], [ds("Patients", [ages.get(x[0], 0) for x in AGE_GROUPS])],
              "Age on 2026-11-25 for living patients; age at death for deceased patients. " + scope, drill="age_group", keys=[x[0] for x in AGE_GROUPS]),
        chart("status", "Patient status", "doughnut", _pairs(st)[0], [ds("Patients", _pairs(st)[1])],
              "Active = visited within 3 years of 2026-11-25; Inactive = no visit for over 3 years; Deceased = death recorded. " + scope,
              drill="status", keys=_pairs(st)[0]),
        chart("blood", "Blood groups", "bar", _pairs(bg)[0], [ds("Patients", _pairs(bg)[1])], scope),
        chart("city", "Top 15 cities", "bar", _pairs(city)[0], [ds("Patients", _pairs(city)[1])], scope, drill="city", keys=_pairs(city)[0], horizontal=True),
        chart("state", "States", "bar", _pairs(state)[0], [ds("Patients", _pairs(state)[1])], scope, drill="state", keys=_pairs(state)[0], horizontal=True),
        chart("marital", "Marital status", "doughnut", _pairs(mar)[0], [ds("Patients", _pairs(mar)[1])], scope),
        chart("occupation", "Top 15 occupations", "bar", _pairs(occ)[0], [ds("Patients", _pairs(occ)[1])], scope, horizontal=True),
        chart("language", "Preferred language", "doughnut", _pairs(lang)[0], [ds("Patients", _pairs(lang)[1])], scope),
    ]}


def registrations(f: F) -> dict:
    w, a = f.dates("p.registration_date")
    pw, pa = f.patient()
    W = _where(w + pw)
    args = tuple(a + pa)
    total = q1(f"SELECT COUNT(*) FROM patient_index p {W}", args)
    yr = q(f"SELECT substr(p.registration_date,1,4) k, COUNT(*) n FROM patient_index p {W} GROUP BY k ORDER BY k", args)
    grain = f.auto_grain()
    tr = q(f"SELECT {_period('p.registration_date', grain)} k, COUNT(*) n FROM patient_index p {W} GROUP BY k ORDER BY k", args)
    mo = q(f"SELECT substr(p.registration_date,1,7) k, COUNT(*) n FROM patient_index p {W} GROUP BY k ORDER BY k", args)
    dlo = f.date_to or REFERENCE_DATE
    d90 = (date.fromisoformat(dlo) - timedelta(days=89)).isoformat()
    dd = q(f"SELECT p.registration_date k, COUNT(*) n FROM patient_index p WHERE p.registration_date BETWEEN ? AND ? "
           f"{'AND ' + ' AND '.join(pw) if pw else ''} GROUP BY k ORDER BY k", (max(d90, f.date_from or d90), dlo, *pa))
    cum, run = [], 0
    for r in yr:
        run += r["n"]
        cum.append(run)
    sy = q(f"SELECT substr(p.registration_date,1,4) k, p.patient_status s, COUNT(*) n FROM patient_index p {W} GROUP BY k, s ORDER BY k", args)
    years = sorted({r["k"] for r in sy})
    stat = {}
    for r in sy:
        stat.setdefault(r["s"], {})[r["k"]] = r["n"]
    # retention: of patients seen in year N, share also seen in year N+1
    ret = q("""SELECT a.y y, COUNT(*) seen, SUM(b.user_id IS NOT NULL) returned FROM patient_years a
               LEFT JOIN patient_years b ON b.user_id = a.user_id AND b.y = a.y + 1 GROUP BY a.y ORDER BY a.y""")
    ret = [r for r in ret if r["y"] < int(REFERENCE_DATE[:4]) and (not f.date_from or str(r["y"]) >= f.date_from[:4]) and (not f.date_to or str(r["y"]) <= f.date_to[:4])]
    d = "New registrations = patients whose registration_date (first hospital visit) falls in the selected range."
    return {"kpis": [kpi("New registrations", total, d)], "charts": [
        chart("by_year", "New registrations by year", "bar", _pairs(yr)[0], [ds("Registrations", _pairs(yr)[1])], d, drill="reg_year", keys=_pairs(yr)[0]),
        chart("trend", f"Registration trend ({grain}ly)", "line", _pairs(tr)[0], [ds("Registrations", _pairs(tr)[1])], d + f" Grouped by {grain}."),
        chart("monthly", "Monthly registrations", "line", _pairs(mo)[0], [ds("Registrations", _pairs(mo)[1])], d),
        chart("daily", "Daily registrations (last 90 days of range)", "bar", _pairs(dd)[0], [ds("Registrations", _pairs(dd)[1])], d),
        chart("cumulative", "Cumulative registrations", "line", _pairs(yr)[0], [ds("Registered patients", cum)], d + " Running total within the range."),
        chart("status_by_year", "Current status by registration year", "bar", years,
              [ds(s, [stat.get(s, {}).get(y, 0) for y in years]) for s in ("Active", "Inactive", "Deceased")],
              "Each registration cohort split by today's patient status.", stacked=True),
        chart("retention", "Year-to-year return rate", "line", [str(r["y"]) for r in ret],
              [ds("% of patients seen in year N who returned in year N+1", [round(100 * r["returned"] / r["seen"], 1) if r["seen"] else 0 for r in ret])],
              "Retention = unique patients with an encounter in year N who also have an encounter in year N+1, divided by unique patients seen in year N.",
              unit="%"),
    ]}


def diseases(f: F) -> dict:
    W, a, join = _enc_filter(f)
    excl = ("AND" if W else "WHERE") + " m.diagnosis_category != 'Preventive'"
    base = f"FROM medical_history m {join} {W} {excl}"
    args = tuple(a)
    top = q(f"SELECT m.diagnosis_code code, m.diagnosis k, COUNT(*) n, COUNT(DISTINCT m.user_id) u {base} GROUP BY m.diagnosis_code ORDER BY u DESC LIMIT 20", args)
    cat = q(f"SELECT m.diagnosis_category k, COUNT(*) n, COUNT(DISTINCT m.user_id) u {base} GROUP BY k ORDER BY u DESC", args)
    ca = q(f"SELECT d.chronic_or_acute k, COUNT(*) n, COUNT(DISTINCT m.user_id) u {base.replace('FROM medical_history m', 'FROM medical_history m JOIN diagnoses d ON d.\"ICD-10_code\" = m.diagnosis_code')} GROUP BY k", args)
    sev = q(f"SELECT m.disease_severity k, COUNT(*) n {base} GROUP BY k ORDER BY n DESC", args)
    dep = q(f"SELECT m.department k, COUNT(*) n, COUNT(DISTINCT m.diagnosis_code) dx {base} GROUP BY k ORDER BY n DESC", args)
    top5 = [r["code"] for r in top[:5]]
    trend_rows = q(f"SELECT substr(m.visit_date,1,4) y, m.diagnosis_code c, COUNT(DISTINCT m.user_id) u {base} AND m.diagnosis_code IN ({','.join('?' * len(top5))}) "
                   f"GROUP BY y, c ORDER BY y", args + tuple(top5)) if top5 else []
    years = sorted({r["y"] for r in trend_rows})
    tmap = {(r["y"], r["c"]): r["u"] for r in trend_rows}
    names = {r["code"]: r["k"] for r in top}
    pop_sql, pa = _seen_patients_sql(f)
    pop = q1(f"SELECT COUNT(*) FROM ({pop_sql})", tuple(pa)) or 1
    dr = "Diagnosis records = encounters coded with the diagnosis. Unique patients = distinct patient IDs with at least one such encounter. Preventive codes (check-ups, vaccination) excluded."
    return {"kpis": [kpi("Diagnosis records", q1(f"SELECT COUNT(*) {base}", args), dr),
                     kpi("Patients with any diagnosis", q1(f"SELECT COUNT(DISTINCT m.user_id) {base}", args), dr),
                     kpi("Distinct diagnoses used", q1(f"SELECT COUNT(DISTINCT m.diagnosis_code) {base}", args), "Distinct ICD-10 codes recorded.")],
            "charts": [
        chart("top", "Top 20 diagnoses", "bar", [r["k"] for r in top], [ds("Unique patients", [r["u"] for r in top]), ds("Diagnosis records", [r["n"] for r in top])],
              dr, drill="disease", keys=[r["code"] for r in top], horizontal=True),
        chart("category", "Diagnosis categories (unique patients)", "doughnut", _pairs(cat)[0], [ds("Unique patients", [r["u"] for r in cat])], dr,
              drill="category", keys=_pairs(cat)[0]),
        chart("category_records", "Diagnosis categories (records)", "bar", _pairs(cat)[0], [ds("Diagnosis records", [r["n"] for r in cat])], dr, horizontal=True),
        chart("chronic", "Chronic vs acute", "bar", _pairs(ca)[0], [ds("Unique patients", [r["u"] for r in ca]), ds("Diagnosis records", [r["n"] for r in ca])],
              "Chronic/acute classification comes from diagnoses.csv. " + dr),
        chart("severity", "Severity of diagnosis encounters", "doughnut", _pairs(sev)[0], [ds("Records", _pairs(sev)[1])],
              "disease_severity recorded at each diagnosis encounter."),
        chart("department", "Diagnosis records by department", "bar", _pairs(dep)[0], [ds("Diagnosis records", _pairs(dep)[1]), ds("Distinct diagnoses", [r["dx"] for r in dep])],
              dr, drill="department", keys=_pairs(dep)[0], horizontal=True),
        chart("trend", "Yearly trend of the top 5 diagnoses (unique patients)", "line", years,
              [ds(names[c], [tmap.get((y, c), 0) for y in years]) for c in top5], "Unique patients per year with an encounter coded with each diagnosis."),
        chart("prevalence", "Prevalence among patients in scope (top 20)", "table", [r["k"] for r in top],
              [ds("ICD-10", [r["code"] for r in top]), ds("Unique patients", [r["u"] for r in top]),
               ds("% of patients in scope", [round(100 * r["u"] / pop, 2) for r in top]), ds("Records", [r["n"] for r in top])],
              f"Prevalence = unique patients with the diagnosis / {pop:,} patients in scope (registered, or seen in the selected range).", drill="disease",
              keys=[r["code"] for r in top]),
    ]}


def departments(f: F) -> dict:
    W, a, join = _enc_filter(f)
    args = tuple(a)
    rows = q(f"SELECT m.department k, COUNT(*) n, COUNT(DISTINCT m.user_id) u FROM medical_history m {join} {W} GROUP BY k ORDER BY n DESC", args)
    aw, aa = _user_table_filter(f, "admissions", "x", "admission_date", "attending_doctor_id")
    adm = q(f"SELECT x.department k, COUNT(*) n {aw} {'AND' if 'WHERE' in aw else 'WHERE'} 1=1 {('AND x.department = ?' if f.department else '')} GROUP BY k ORDER BY n DESC",
            tuple(aa) + ((f.department,) if f.department else ()))
    sw, sa = _user_table_filter(f, "surgeries", "s", "surgery_date", "surgeon_id")
    srg = q(f"SELECT d.department k, COUNT(*) n {sw.replace('FROM surgeries s', 'FROM surgeries s JOIN doctors d ON d.doctor_id = s.surgeon_id')} "
            f"{('AND' if 'WHERE' in sw else 'WHERE') + ' d.department = ?' if f.department else ''} GROUP BY k ORDER BY n DESC",
            tuple(sa) + ((f.department,) if f.department else ()))
    grain = f.auto_grain()
    top5 = [r["k"] for r in rows[:5]]
    tr = q(f"SELECT {_period('m.visit_date', grain)} p, m.department k, COUNT(*) n FROM medical_history m {join} {W} GROUP BY p, k ORDER BY p", args)
    periods = sorted({r["p"] for r in tr})
    tmap = {(r["p"], r["k"]): r["n"] for r in tr}
    d = "Visits = encounters recorded in the department (medical_history). Unique patients = distinct patient IDs seen by the department."
    return {"kpis": [kpi("Departments with visits", len(rows), d)], "charts": [
        chart("visits", "Visits by department", "bar", _pairs(rows)[0], [ds("Visits", _pairs(rows)[1])], d, drill="department", keys=_pairs(rows)[0], horizontal=True),
        chart("patients", "Unique patients by department", "bar", _pairs(rows)[0], [ds("Unique patients", [r["u"] for r in rows])], d, drill="department",
              keys=_pairs(rows)[0], horizontal=True),
        chart("admissions", "Admissions by department", "bar", _pairs(adm)[0], [ds("Admissions", _pairs(adm)[1])],
              "Admissions (admissions.csv) by the admitting department, admission_date in range.", drill="department", keys=_pairs(adm)[0], horizontal=True),
        chart("surgeries", "Surgeries by surgeon's department", "bar", _pairs(srg)[0], [ds("Surgeries", _pairs(srg)[1])],
              "Each operation in surgeries.csv counted once, attributed to the operating surgeon's department.", horizontal=True),
        chart("trend", f"Visits trend - top 5 departments ({grain}ly)", "line", periods, [ds(k, [tmap.get((p, k), 0) for p in periods]) for k in top5], d),
    ]}


def doctors(f: F) -> dict:
    st = q("SELECT doctor_status k, COUNT(*) n FROM doctors GROUP BY k ORDER BY n DESC")
    sp = q("SELECT specialization k, COUNT(*) n FROM doctors WHERE doctor_status IN ('Active','On Leave') GROUP BY k ORDER BY n DESC")
    dp = q("SELECT department k, COUNT(*) n FROM doctors WHERE doctor_status IN ('Active','On Leave') GROUP BY k ORDER BY n DESC")
    W, a, join = _enc_filter(f)
    enc = {r["d"]: r for r in q(f"SELECT m.doctor_id d, COUNT(*) n, COUNT(DISTINCT m.user_id) u FROM medical_history m {join} {W} GROUP BY d", tuple(a))}
    aw, aa = _user_table_filter(f, "admissions", "x", "admission_date")
    adm = {r["d"]: r["n"] for r in q(f"SELECT x.attending_doctor_id d, COUNT(*) n {aw} GROUP BY d", tuple(aa))}
    sw, sa = _user_table_filter(f, "surgeries", "s", "surgery_date")
    srg = {r["d"]: r["n"] for r in q(f"SELECT s.surgeon_id d, COUNT(*) n {sw} GROUP BY d", tuple(sa))}
    rw, ra = _user_table_filter(f, "medications", "r", "start_date")
    rx = {r["d"]: r["n"] for r in q(f"SELECT r.prescribed_by_doctor_id d, COUNT(*) n {rw} GROUP BY d", tuple(ra))}
    docs = q("SELECT doctor_id, doctor_name, department, specialization, doctor_status FROM doctors ORDER BY doctor_id")
    if f.department:
        docs = [x for x in docs if x["department"] == f.department]
    if f.doctor_id:
        docs = [x for x in docs if x["doctor_id"] == f.doctor_id]
    table = sorted(docs, key=lambda x: -(enc.get(x["doctor_id"], {}).get("n", 0) + srg.get(x["doctor_id"], 0)))
    table = [x for x in table if enc.get(x["doctor_id"]) or srg.get(x["doctor_id"]) or adm.get(x["doctor_id"])][:40]
    d = ("Workload counts only - they are not quality or performance indicators. Consultations = encounters (medical_history.doctor_id); "
         "patients = distinct patient IDs among them; admissions = admissions.attending_doctor_id; surgeries = surgeries.surgeon_id "
         "(each operation counted once; completed OT schedule entries are the same operations and are not added again).")
    return {"kpis": [kpi("Total doctors", sum(r["n"] for r in st), "All doctor records, any status."),
                     kpi("Active doctors", next((r["n"] for r in st if r["k"] == "Active"), 0), "doctor_status = Active.")], "charts": [
        chart("status", "Doctors by status", "doughnut", _pairs(st)[0], [ds("Doctors", _pairs(st)[1])], "All doctor records."),
        chart("specialization", "Current doctors by specialization", "bar", _pairs(sp)[0], [ds("Doctors", _pairs(sp)[1])], "Active and on-leave doctors.", horizontal=True),
        chart("department", "Current doctors by department", "bar", _pairs(dp)[0], [ds("Doctors", _pairs(dp)[1])], "Active and on-leave doctors.",
              drill="department", keys=_pairs(dp)[0], horizontal=True),
        chart("workload", "Doctor workload (top 40)", "table", [x["doctor_name"] for x in table],
              [ds("Doctor ID", [x["doctor_id"] for x in table]), ds("Department", [x["department"] for x in table]),
               ds("Status", [x["doctor_status"] for x in table]),
               ds("Patients", [enc.get(x["doctor_id"], {}).get("u", 0) for x in table]), ds("Consultations", [enc.get(x["doctor_id"], {}).get("n", 0) for x in table]),
               ds("Admissions", [adm.get(x["doctor_id"], 0) for x in table]), ds("Surgeries", [srg.get(x["doctor_id"], 0) for x in table]),
               ds("Prescriptions", [rx.get(x["doctor_id"], 0) for x in table])], d, drill="doctor", keys=[x["doctor_id"] for x in table]),
    ]}


def visits(f: F) -> dict:
    W, a, join = _enc_filter(f)
    args = tuple(a)
    base = f"FROM medical_history m {join} {W}"
    total = q1(f"SELECT COUNT(*) {base}", args)
    pts = q1(f"SELECT COUNT(DISTINCT m.user_id) {base}", args)
    cls = {r["k"]: r["n"] for r in q(f"SELECT {VISIT_CLASS} k, COUNT(*) n {base} GROUP BY k", args)}
    first = q1(f"SELECT COUNT(*) {base.replace('FROM medical_history m', 'FROM medical_history m JOIN first_visits fv ON fv.user_id = m.user_id')} "
               f"{'AND' if W else 'WHERE'} m.visit_date = fv.f", args)
    grain = f.auto_grain()
    tr = q(f"SELECT {_period('m.visit_date', grain)} p, {VISIT_CLASS} k, COUNT(*) n {base} GROUP BY p, k ORDER BY p", args)
    periods = sorted({r["p"] for r in tr})
    tmap = {(r["p"], r["k"]): r["n"] for r in tr}
    vt = q(f"SELECT m.visit_type k, COUNT(*) n {base} GROUP BY k ORDER BY n DESC", args)
    fr = q(f"""SELECT substr(m.visit_date,1,4) y, SUM(m.visit_date = fv.f) first, SUM(m.visit_date != fv.f) ret {base.replace('FROM medical_history m', 'FROM medical_history m JOIN first_visits fv ON fv.user_id = m.user_id')} GROUP BY y ORDER BY y""", args)
    fdef = "First-time visit = the patient's first-ever encounter at the hospital; returning = any later encounter."
    return {"kpis": [kpi("Total encounters", total, "Rows in medical_history matching the filters."), kpi("Unique patients", pts, "Distinct patient IDs."),
                     kpi("OPD visits", cls.get("OPD", 0), VISIT_CLASS_DEF), kpi("IPD (admission) encounters", cls.get("IPD", 0), VISIT_CLASS_DEF),
                     kpi("Emergency visits", cls.get("Emergency", 0), VISIT_CLASS_DEF), kpi("First-time visits", first, fdef),
                     kpi("Returning visits", total - first, fdef), kpi("Average visits per patient", round(total / pts, 2) if pts else 0, "Encounters / unique patients.", "decimal")],
            "charts": [
        chart("trend", f"Visits by type ({grain}ly)", "bar", periods, [ds(k, [tmap.get((p, k), 0) for p in periods]) for k in ("OPD", "IPD", "Emergency")],
              VISIT_CLASS_DEF, stacked=True),
        chart("types", "Visit types", "doughnut", _pairs(vt)[0], [ds("Encounters", _pairs(vt)[1])], "visit_type as recorded."),
        chart("first_vs_returning", "First-time vs returning visits by year", "bar", [r["y"] for r in fr],
              [ds("First-time", [r["first"] for r in fr]), ds("Returning", [r["ret"] for r in fr])], fdef, stacked=True),
    ]}


def admissions(f: F) -> dict:
    fw, fa = _user_table_filter(f, "admissions", "x", "admission_date", "attending_doctor_id")
    extra = ("AND" if "WHERE" in fw else "WHERE") + " x.department = ?" if f.department else ""
    base, args = f"{fw} {extra}", tuple(fa) + ((f.department,) if f.department else ())
    total = q1(f"SELECT COUNT(*) {base}", args)
    los = q1(f"SELECT ROUND(AVG(CAST(x.length_of_stay_days AS REAL)), 2) {base} {'AND' if 'WHERE' in base else 'WHERE'} x.discharge_date != ''", args)
    icu = q1(f"SELECT COUNT(*) {base} {'AND' if 'WHERE' in base else 'WHERE'} x.icu_stay = 'Yes'", args)
    yr = q(f"SELECT substr(x.admission_date,1,4) k, COUNT(*) n {base} GROUP BY k ORDER BY k", args)
    dep = q(f"SELECT x.department k, COUNT(*) n, ROUND(AVG(CAST(x.length_of_stay_days AS REAL)),2) l, SUM(x.icu_stay='Yes') i {base} GROUP BY k ORDER BY n DESC", args)
    typ = q(f"SELECT x.admission_type k, COUNT(*) n {base} GROUP BY k ORDER BY n DESC", args)
    st = q(f"SELECT x.admission_status k, COUNT(*) n {base} GROUP BY k ORDER BY n DESC", args)
    out = q(f"SELECT x.discharge_condition k, COUNT(*) n {base} GROUP BY k ORDER BY n DESC LIMIT 12", args)
    d = "Admissions from admissions.csv with admission_date in range."
    return {"kpis": [kpi("Total admissions", total, d), kpi("Average length of stay (days)", los or 0, "Mean length_of_stay_days of completed admissions.", "decimal"),
                     kpi("ICU admissions", icu, "Admissions with icu_stay = Yes."), kpi("ICU share", f"{round(100 * icu / total, 1) if total else 0}%", "ICU admissions / admissions.", "text")],
            "charts": [
        chart("by_year", "Admissions by year", "bar", _pairs(yr)[0], [ds("Admissions", _pairs(yr)[1])], d),
        chart("by_department", "Admissions by department", "bar", _pairs(dep)[0], [ds("Admissions", _pairs(dep)[1]), ds("ICU admissions", [r["i"] for r in dep])], d,
              drill="department", keys=_pairs(dep)[0], horizontal=True),
        chart("los", "Average length of stay by department (days)", "bar", _pairs(dep)[0], [ds("Avg LOS (days)", [r["l"] for r in dep])],
              "Mean length_of_stay_days per admitting department.", horizontal=True, unit="days"),
        chart("types", "Admission types", "doughnut", _pairs(typ)[0], [ds("Admissions", _pairs(typ)[1])], d),
        chart("status", "Admission status", "doughnut", _pairs(st)[0], [ds("Admissions", _pairs(st)[1])], d),
        chart("outcomes", "Discharge outcomes", "bar", _pairs(out)[0], [ds("Admissions", _pairs(out)[1])], "discharge_condition recorded at discharge.", horizontal=True),
    ]}


def surgeries(f: F) -> dict:
    fw, fa = _user_table_filter(f, "surgeries", "s", "surgery_date", "surgeon_id")
    j = fw.replace("FROM surgeries s", "FROM surgeries s JOIN doctors d ON d.doctor_id = s.surgeon_id")
    extra = (("AND" if "WHERE" in j else "WHERE") + " d.department = ?") if f.department else ""
    base, args = f"{j} {extra}", tuple(fa) + ((f.department,) if f.department else ())
    total = q1(f"SELECT COUNT(*) {base}", args)
    top = q(f"SELECT s.surgery_name k, COUNT(*) n {base} GROUP BY k ORDER BY n DESC LIMIT 15", args)
    dep = q(f"SELECT d.department k, COUNT(*) n {base} GROUP BY k ORDER BY n DESC", args)
    sur = q(f"SELECT d.doctor_name || ' (' || d.doctor_id || ')' k, s.surgeon_id id, COUNT(*) n {base} GROUP BY s.surgeon_id ORDER BY n DESC LIMIT 15", args)
    yr = q(f"SELECT substr(s.surgery_date,1,4) k, COUNT(*) n {base} GROUP BY k ORDER BY k", args)
    rec = q(f"SELECT s.recovery_status k, COUNT(*) n {base} GROUP BY k ORDER BY n DESC", args)
    comp = q(f"SELECT s.complications k, COUNT(*) n {base} {'AND' if 'WHERE' in base else 'WHERE'} s.complications != 'None' GROUP BY k ORDER BY n DESC LIMIT 12", args)
    pri = q(f"SELECT s.priority k, COUNT(*) n {base} GROUP BY k", args)
    ow, oa = f.dates("operation_date")
    if f.doctor_id:
        ow.append("doctor_id = ?")
        oa.append(f.doctor_id)
    sch = q(f"SELECT schedule_status k, COUNT(*) n FROM operation_schedule {_where(ow)} GROUP BY k ORDER BY n DESC", tuple(oa))
    ncomp = sum(r["n"] for r in comp)
    d = "Operations from surgeries.csv (one row per operation) with surgery_date in range; department = operating surgeon's department."
    return {"kpis": [kpi("Total surgeries", total, d), kpi("With complications", ncomp, "complications != 'None'."),
                     kpi("Complication rate", f"{round(100 * ncomp / total, 1) if total else 0}%", "Operations with a recorded complication / operations (synthetic).", "text")],
            "charts": [
        chart("top", "Most common surgeries", "bar", _pairs(top)[0], [ds("Operations", _pairs(top)[1])], d, horizontal=True),
        chart("department", "Surgeries by department", "bar", _pairs(dep)[0], [ds("Operations", _pairs(dep)[1])], d, drill="department", keys=_pairs(dep)[0], horizontal=True),
        chart("surgeon", "Surgeries by surgeon (top 15)", "bar", _pairs(sur)[0], [ds("Operations", _pairs(sur)[1])], d + " Workload only, not a quality measure.",
              drill="doctor", keys=[r["id"] for r in sur], horizontal=True),
        chart("by_year", "Surgeries by year", "bar", _pairs(yr)[0], [ds("Operations", _pairs(yr)[1])], d),
        chart("priority", "Elective vs emergency", "doughnut", _pairs(pri)[0], [ds("Operations", _pairs(pri)[1])], d),
        chart("recovery", "Recovery status", "doughnut", _pairs(rec)[0], [ds("Operations", _pairs(rec)[1])], d),
        chart("complications", "Recorded complications", "bar", _pairs(comp)[0], [ds("Operations", _pairs(comp)[1])], "Operations by complication type.", horizontal=True),
        chart("schedule", "Operation-theatre bookings by status", "bar", _pairs(sch)[0], [ds("Bookings", _pairs(sch)[1])],
              "operation_schedule.csv entries in range. 'Completed' entries are the same operations as surgeries.csv (not additional ones); "
              "Scheduled/Emergency Slot entries are future bookings after 2026-11-25."),
    ]}


def labs(f: F) -> dict:
    fw, fa = _user_table_filter(f, "lab_reports", "l", "test_date", "ordered_by_doctor_id", dept_via_encounter=True)
    args = tuple(fa)
    reports = q1(f"SELECT COUNT(DISTINCT l.report_id) {fw}", args)
    params = q1(f"SELECT COUNT(*) {fw}", args)
    top = q(f"SELECT l.test_name k, COUNT(DISTINCT l.report_id) n {fw} GROUP BY k ORDER BY n DESC LIMIT 15", args)
    flags = q(f"SELECT l.abnormal_flag k, COUNT(*) n {fw} GROUP BY k ORDER BY n DESC", args)
    labels_map = {"N": "Normal", "H": "High", "L": "Low", "HH": "Critical high", "LL": "Critical low", "B": "Borderline", "A": "Abnormal (qualitative)"}
    grain = f.auto_grain()
    vol = q(f"SELECT {_period('l.test_date', grain)} k, COUNT(DISTINCT l.report_id) n {fw} GROUP BY k ORDER BY k", args)
    ab = q(f"SELECT l.test_name k, ROUND(100.0 * SUM(l.abnormal_flag != 'N') / COUNT(*), 1) pct, COUNT(*) n {fw} GROUP BY k HAVING n >= 50 ORDER BY pct DESC LIMIT 15", args)
    jw = fw if "medical_history me" in fw else fw.replace("FROM lab_reports l", "FROM lab_reports l JOIN medical_history me ON me.encounter_id = l.encounter_id")
    dep = q(f"SELECT me.department k, COUNT(DISTINCT l.report_id) n {jw} GROUP BY k ORDER BY n DESC", args)
    d = "Test reports = distinct report_id (one ordered test). Result rows = individual parameters within reports. Flags are the recorded abnormal_flag values."
    return {"kpis": [kpi("Test reports", reports, d), kpi("Result parameters", params, d),
                     kpi("Abnormal parameters", sum(r["n"] for r in flags if r["k"] != "N"), "abnormal_flag other than N.")], "charts": [
        chart("top", "Most frequently performed tests", "bar", _pairs(top)[0], [ds("Reports", _pairs(top)[1])], d, drill="test", keys=_pairs(top)[0], horizontal=True),
        chart("flags", "Normal vs abnormal results", "doughnut", [labels_map.get(r["k"], r["k"]) for r in flags], [ds("Result parameters", _pairs(flags)[1])], d),
        chart("volume", f"Test volume ({grain}ly)", "line", _pairs(vol)[0], [ds("Reports", _pairs(vol)[1])], d),
        chart("abnormal_by_test", "Share of abnormal results by test (tests with >= 50 results)", "bar", [r["k"] for r in ab], [ds("% abnormal", [r["pct"] for r in ab])],
              "Abnormal = abnormal_flag other than N (includes borderline). Not a clinical conclusion.", unit="%", horizontal=True),
        chart("department", "Tests by ordering department", "bar", _pairs(dep)[0], [ds("Reports", _pairs(dep)[1])],
              "Department of the encounter that ordered the test.", drill="department", keys=_pairs(dep)[0], horizontal=True),
    ]}


def mortality(f: F) -> dict:
    w, a = f.dates("r.date_of_death")
    joins = "JOIN patient_index p ON p.user_id = r.user_id"
    pw, pa = f.patient()
    if f.department:
        joins += " JOIN admissions x ON x.admission_id = r.hospitalization_id"
        w.append("x.department = ?")
        a.append(f.department)
    base = f"FROM mortality_records r {joins} {_where(w + pw)}"
    args = tuple(a + pa)
    total = q1(f"SELECT COUNT(*) {base}", args)
    yr = q(f"SELECT substr(r.date_of_death,1,4) k, COUNT(*) n {base} GROUP BY k ORDER BY k", args)
    seen = {r["y"]: r["n"] for r in q("SELECT substr(visit_date,1,4) y, COUNT(DISTINCT user_id) n FROM medical_history GROUP BY y")}
    cause = q(f"SELECT r.primary_cause k, COUNT(*) n {base} GROUP BY k ORDER BY n DESC LIMIT 12", args)
    ages = {g[0]: 0 for g in AGE_GROUPS}
    for r in q(f"SELECT CAST(r.age_at_death AS INTEGER) a, COUNT(*) n {base} GROUP BY a", args):
        for lab, lo, hi in AGE_GROUPS:
            if lo <= r["a"] <= hi:
                ages[lab] += r["n"]
    typ = q(f"SELECT r.death_type k, COUNT(*) n {base} GROUP BY k ORDER BY n DESC", args)
    dep = q(f"SELECT x2.department k, COUNT(*) n {base.replace('FROM mortality_records r', 'FROM mortality_records r JOIN admissions x2 ON x2.admission_id = r.hospitalization_id')} GROUP BY k ORDER BY n DESC", args)
    d = SYNTHETIC + " Deaths from mortality_records.csv with date_of_death in range. Raw counts are not quality indicators."
    return {"kpis": [kpi("Deaths recorded", total, d), kpi("In-hospital deaths", next((r["n"] for r in typ if r["k"] == "In-hospital death"), 0), d)], "charts": [
        chart("by_year", "Deaths by year", "bar", _pairs(yr)[0], [ds("Deaths", _pairs(yr)[1])], d),
        chart("crude_rate", "Deaths per 1,000 patients seen that year (crude, synthetic)", "line", _pairs(yr)[0],
              [ds("Per 1,000 patients seen", [round(1000 * r["n"] / seen.get(r["k"], 1), 1) for r in yr])],
              "Crude ratio = deaths in the year / unique patients with an encounter that year x 1,000. Not risk-adjusted; synthetic data."),
        chart("causes", "Leading recorded causes of death", "bar", _pairs(cause)[0], [ds("Deaths", _pairs(cause)[1])], d, horizontal=True),
        chart("age", "Age group at death", "bar", list(ages), [ds("Deaths", list(ages.values()))], d),
        chart("type", "Death type", "doughnut", _pairs(typ)[0], [ds("Deaths", _pairs(typ)[1])], d),
        chart("department", "In-hospital deaths by admitting department", "bar", _pairs(dep)[0], [ds("Deaths", _pairs(dep)[1])],
              "Only deaths linked to a hospitalisation (hospitalization_id) have a department.", horizontal=True),
    ]}


def medications(f: F) -> dict:
    fw, fa = _user_table_filter(f, "medications", "r", "start_date", "prescribed_by_doctor_id", dept_via_encounter=True)
    args = tuple(fa)
    total = q1(f"SELECT COUNT(*) {fw}", args)
    pts = q1(f"SELECT COUNT(DISTINCT r.user_id) {fw}", args)
    top = q(f"SELECT r.medication_name k, COUNT(*) n, COUNT(DISTINCT r.user_id) u {fw} GROUP BY k ORDER BY n DESC LIMIT 20", args)
    st = q(f"SELECT r.medication_status k, COUNT(*) n {fw} GROUP BY k ORDER BY n DESC", args)
    grain = f.auto_grain()
    tr = q(f"SELECT {_period('r.start_date', grain)} k, COUNT(*) n {fw} GROUP BY k ORDER BY k", args)
    jw = fw if "medical_history me" in fw else fw.replace("FROM medications r", "FROM medications r JOIN medical_history me ON me.encounter_id = r.encounter_id")
    dep = q(f"SELECT me.department k, COUNT(*) n {jw} GROUP BY k ORDER BY n DESC", args)
    doc = q(f"SELECT d.doctor_name || ' (' || d.doctor_id || ')' k, r.prescribed_by_doctor_id id, COUNT(*) n "
            f"{fw.replace('FROM medications r', 'FROM medications r JOIN doctors d ON d.doctor_id = r.prescribed_by_doctor_id')} GROUP BY r.prescribed_by_doctor_id ORDER BY n DESC LIMIT 15", args)
    d = "Prescriptions = rows in medications.csv with start_date in range; unique patients = distinct patient IDs receiving them. Counts only - not prescribing quality."
    return {"kpis": [kpi("Prescriptions", total, d), kpi("Patients receiving prescriptions", pts, d),
                     kpi("Currently active", next((r["n"] for r in st if r["k"] == "Active"), 0), "medication_status = Active.")], "charts": [
        chart("top", "Most prescribed medications", "bar", [r["k"] for r in top], [ds("Prescriptions", [r["n"] for r in top]), ds("Unique patients", [r["u"] for r in top])],
              d, drill="medication", keys=[r["k"] for r in top], horizontal=True),
        chart("status", "Prescription status", "doughnut", _pairs(st)[0], [ds("Prescriptions", _pairs(st)[1])],
              "Active / Completed (course finished) / Discontinued / Changed (dose or drug switched)."),
        chart("trend", f"Prescription trend ({grain}ly)", "line", _pairs(tr)[0], [ds("Prescriptions", _pairs(tr)[1])], d),
        chart("department", "Prescriptions by department", "bar", _pairs(dep)[0], [ds("Prescriptions", _pairs(dep)[1])], "Department of the prescribing encounter.",
              drill="department", keys=_pairs(dep)[0], horizontal=True),
        chart("doctor", "Prescriptions by doctor (top 15)", "bar", _pairs(doc)[0], [ds("Prescriptions", _pairs(doc)[1])], d, drill="doctor", keys=[r["id"] for r in doc],
              horizontal=True),
    ]}


def finance(f: F) -> dict:
    fw, fa = _user_table_filter(f, "billing_records", "b", "invoice_date", dept_via_encounter=True)
    args = tuple(fa)
    s = q(f"""SELECT COUNT(*) invoices, SUM(CAST(b.gross_amount AS REAL)) gross, SUM(CAST(b.discount AS REAL)) disc, SUM(CAST(b.insurance_covered AS REAL)) ins,
              SUM(CAST(b.patient_payable AS REAL)) payable, SUM(CAST(b.amount_paid AS REAL)) paid, SUM(CAST(b.outstanding_balance AS REAL)) outstanding {fw}""", args)[0]
    grain = f.auto_grain()
    tr = q(f"""SELECT {_period('b.invoice_date', grain)} k, SUM(CAST(b.gross_amount AS REAL)) g, SUM(CAST(b.amount_paid AS REAL)) p,
               SUM(CAST(b.insurance_covered AS REAL)) i {fw} GROUP BY k ORDER BY k""", args)
    jw = fw if "medical_history me" in fw else fw.replace("FROM billing_records b", "FROM billing_records b JOIN medical_history me ON me.encounter_id = b.encounter_id")
    dep = q(f"SELECT me.department k, SUM(CAST(b.gross_amount AS REAL)) g {jw} GROUP BY k ORDER BY g DESC", args)
    ps = q(f"SELECT b.payment_status k, COUNT(*) n {fw} GROUP BY k ORDER BY n DESC", args)
    pm = q(f"SELECT b.payment_method k, COUNT(*) n {fw} GROUP BY k ORDER BY n DESC LIMIT 10", args)
    cw, ca = _user_table_filter(f, "insurance_claims", "c", "claim_date")
    cl = q(f"SELECT c.claim_status k, COUNT(*) n, SUM(CAST(c.claimed_amount AS REAL)) cl, SUM(CAST(c.approved_amount AS REAL)) ap {cw} GROUP BY k ORDER BY n DESC", tuple(ca))
    d = ("Billed = gross_amount of invoices dated in range (one invoice per encounter, each counted once). Discounts reduce the payable amount. "
         "Insurance covered = cashless amounts settled by insurers. Collected from patients = amount_paid. Outstanding = outstanding_balance still due from patients.")
    r = lambda x: round(x or 0)  # noqa: E731
    return {"kpis": [kpi("Total billed", r(s["gross"]), d, "inr"), kpi("Collected from patients", r(s["paid"]), d, "inr"),
                     kpi("Covered by insurance (cashless)", r(s["ins"]), d, "inr"), kpi("Discounts", r(s["disc"]), d, "inr"),
                     kpi("Outstanding balance", r(s["outstanding"]), d, "inr"), kpi("Invoices", s["invoices"] or 0, "Invoices dated in range.")],
            "charts": [
        chart("revenue", f"Billed vs collected ({grain}ly)", "line", _pairs(tr)[0],
              [ds("Billed (₹)", [r(x["g"]) for x in tr]), ds("Collected from patients (₹)", [r(x["p"]) for x in tr]), ds("Insurance covered (₹)", [r(x["i"]) for x in tr])],
              d, unit="₹"),
        chart("department", "Billing by department", "bar", _pairs(dep)[0], [ds("Billed (₹)", [r(x["g"]) for x in dep])], "Department of the billed encounter.",
              unit="₹", drill="department", keys=_pairs(dep)[0], horizontal=True),
        chart("payment_status", "Invoice payment status", "doughnut", _pairs(ps)[0], [ds("Invoices", _pairs(ps)[1])], "payment_status per invoice."),
        chart("payment_method", "Payment methods", "bar", _pairs(pm)[0], [ds("Invoices", _pairs(pm)[1])], "payment_method per invoice.", horizontal=True),
        chart("claims", "Insurance claims by status", "bar", _pairs(cl)[0], [ds("Claims", _pairs(cl)[1])], "insurance_claims.csv with claim_date in range."),
        chart("claim_amounts", "Claimed vs approved amount by claim status", "bar", _pairs(cl)[0],
              [ds("Claimed (₹)", [r(x["cl"]) for x in cl]), ds("Approved (₹)", [r(x["ap"]) for x in cl])], "Amounts from insurance_claims.csv.", unit="₹"),
    ]}


SECTIONS = {"demographics": demographics, "registrations": registrations, "diseases": diseases, "departments": departments, "doctors": doctors,
            "visits": visits, "admissions": admissions, "surgeries": surgeries, "labs": labs, "mortality": mortality, "medications": medications,
            "finance": finance}


def section(name: str, filters: dict) -> dict:
    if name not in SECTIONS:
        raise KeyError(name)
    f = F(filters)

    def run():
        out = SECTIONS[name](f)
        out["section"] = name
        out["filters"] = f.describe()
        out["note"] = SYNTHETIC
        return out
    return cache.cached(cache.key("analytics", name, filters), run)


def data_range() -> dict:
    def mm(t, c):
        r = q(f"SELECT MIN({c}) a, MAX({c}) b FROM {t} WHERE {c} != ''")[0]
        return {"min": r["a"], "max": r["b"]}
    return cache.cached("data_range", lambda: {
        "reference_date": REFERENCE_DATE, "encounters": mm("medical_history", "visit_date"), "registrations": mm("patient_index", "registration_date"),
        "admissions": mm("admissions", "admission_date"), "surgeries": mm("surgeries", "surgery_date"), "labs": mm("lab_reports", "test_date"),
        "billing": mm("billing_records", "invoice_date"), "deaths": mm("mortality_records", "date_of_death"),
        "operation_schedule": mm("operation_schedule", "operation_date"),
        "departments": [r["department"] for r in q("SELECT DISTINCT department FROM medical_history ORDER BY 1")],
    })


# ---------------------------------------------------------------- drill-down
def drill(kind: str, key: str, filters: dict) -> dict:
    f = F(filters)

    def run():
        W, a, join = _enc_filter(f)
        args = tuple(a)
        cond, cargs, title, patient_filter = None, (), key, {}
        if kind == "disease":
            cond, cargs = "m.diagnosis_code = ?", (key,)
            title = q1('SELECT disease_name FROM diagnoses WHERE "ICD-10_code"=?', (key,)) or key
            patient_filter = {"diagnosis": key}
        elif kind == "category":
            cond, cargs, patient_filter = "m.diagnosis_category = ?", (key,), {}
        elif kind == "department":
            cond, cargs, patient_filter = "m.department = ?", (key,), {"department": key}
        elif kind == "doctor":
            cond, cargs = "m.doctor_id = ?", (key,)
            title = q1("SELECT doctor_name || ' (' || doctor_id || ')' FROM doctors WHERE doctor_id=?", (key,)) or key
            patient_filter = {"doctor": key}
        elif kind in ("city", "state", "gender", "status"):
            col = {"city": "city", "state": "state", "gender": "gender", "status": "patient_status"}[kind]
            pts = q(f"SELECT user_id, first_name || ' ' || last_name name, age, gender, city, patient_status FROM patient_index WHERE {col} = ? ORDER BY user_id LIMIT 50", (key,))
            n = q1(f"SELECT COUNT(*) FROM patient_index WHERE {col} = ?", (key,))
            enc = q1(f"SELECT COUNT(*) FROM medical_history m JOIN patient_index p USING(user_id) WHERE p.{col} = ?", (key,))
            return {"kind": kind, "key": key, "title": f"{kind.title()}: {key}", "kpis": [kpi("Patients", n), kpi("Their encounters", enc)],
                    "charts": [], "patients": pts, "patient_filter": {{"status": "status"}.get(kind, kind): key}}
        elif kind == "medication":
            pts = q("SELECT DISTINCT r.user_id FROM medications r WHERE r.medication_name = ? LIMIT 50", (key,))
            yr = q("SELECT substr(start_date,1,4) k, COUNT(*) n FROM medications WHERE medication_name=? GROUP BY k ORDER BY k", (key,))
            return {"kind": kind, "key": key, "title": key, "kpis": [kpi("Prescriptions", sum(r["n"] for r in yr)),
                    kpi("Unique patients", q1("SELECT COUNT(DISTINCT user_id) FROM medications WHERE medication_name=?", (key,)))],
                    "charts": [chart("by_year", "Prescriptions by year", "bar", _pairs(yr)[0], [ds("Prescriptions", _pairs(yr)[1])], "start_date year.")],
                    "patients": _patient_rows([r["user_id"] for r in pts]), "patient_filter": {}}
        elif kind == "test":
            yr = q("SELECT substr(test_date,1,4) k, COUNT(DISTINCT report_id) n FROM lab_reports WHERE test_name=? GROUP BY k ORDER BY k", (key,))
            fl = q("SELECT abnormal_flag k, COUNT(*) n FROM lab_reports WHERE test_name=? GROUP BY k", (key,))
            return {"kind": kind, "key": key, "title": key, "kpis": [kpi("Reports", sum(r["n"] for r in yr)),
                    kpi("Unique patients", q1("SELECT COUNT(DISTINCT user_id) FROM lab_reports WHERE test_name=?", (key,)))],
                    "charts": [chart("by_year", "Reports by year", "bar", _pairs(yr)[0], [ds("Reports", _pairs(yr)[1])], "Distinct reports per year."),
                               chart("flags", "Result flags", "doughnut", _pairs(fl)[0], [ds("Parameters", _pairs(fl)[1])], "abnormal_flag distribution.")],
                    "patients": [], "patient_filter": {}}
        else:
            return {"error": f"Drill-down for '{kind}' is not supported."}
        sep = "AND" if W else "WHERE"
        base = f"FROM medical_history m {join} {W} {sep} {cond}"
        allargs = args + cargs
        recs = q1(f"SELECT COUNT(*) {base}", allargs)
        pts = q1(f"SELECT COUNT(DISTINCT m.user_id) {base}", allargs)
        yr = q(f"SELECT substr(m.visit_date,1,4) k, COUNT(*) n, COUNT(DISTINCT m.user_id) u {base} GROUP BY k ORDER BY k", allargs)
        second = q(f"SELECT m.department k, COUNT(*) n FROM medical_history m {join} {W} {sep} {cond} GROUP BY k ORDER BY n DESC LIMIT 12", allargs) \
            if kind != "department" else q(f"SELECT m.diagnosis k, COUNT(DISTINCT m.user_id) n {base} AND m.diagnosis_category != 'Preventive' GROUP BY k ORDER BY n DESC LIMIT 12", allargs)
        plist = [r["user_id"] for r in q(f"SELECT DISTINCT m.user_id {base} ORDER BY m.user_id LIMIT 50", allargs)]
        return {"kind": kind, "key": key, "title": title, "filters": f.describe(),
                "kpis": [kpi("Unique patients", pts, "Distinct patient IDs."), kpi("Encounter records", recs, "Rows in medical_history.")],
                "charts": [chart("by_year", "By year", "bar", _pairs(yr)[0], [ds("Unique patients", [r["u"] for r in yr]), ds("Records", _pairs(yr)[1])],
                                 "Per calendar year of the encounter."),
                           chart("breakdown", "Departments" if kind != "department" else "Top diagnoses (unique patients)", "bar", _pairs(second)[0],
                                 [ds("Count", _pairs(second)[1])], "", horizontal=True)],
                "patients": _patient_rows(plist), "patient_filter": patient_filter}
    return cache.cached(cache.key("drill", kind, key, filters), run)


def _patient_rows(ids: list[str]) -> list[dict]:
    if not ids:
        return []
    return q(f"SELECT user_id, first_name || ' ' || last_name name, age, gender, city, patient_status FROM patient_index WHERE user_id IN ({','.join('?' * len(ids))}) ORDER BY user_id", tuple(ids))
