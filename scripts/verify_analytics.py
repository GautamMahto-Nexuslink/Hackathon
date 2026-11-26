"""Cross-check dashboard/analytics API figures against direct pandas calculations on the source CSVs.

Usage:  uv run python scripts/verify_analytics.py          (uses an in-process test client; no server needed)
"""
from __future__ import annotations

import hashlib
import secrets
import sys
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fastapi.testclient import TestClient  # noqa: E402

from server.app import app  # noqa: E402

K = ROOT / "data" / "knowledge"


def main() -> int:
    rd = lambda n, **kw: pd.read_csv(K / f"{n}.csv", dtype=str, keep_default_na=False, **kw)  # noqa: E731
    pi, mh = rd("patient_index"), rd("medical_history", usecols=["user_id", "visit_date", "visit_type", "department", "diagnosis_code", "diagnosis_category"])
    adm, srg, mort = rd("admissions"), rd("surgeries"), rd("mortality_records")
    labs = rd("lab_reports", usecols=["report_id", "test_date"])
    bill = rd("billing_records", usecols=["invoice_date", "gross_amount", "amount_paid", "outstanding_balance", "insurance_covered"])
    rx, claims, docs = rd("medications", usecols=["prescription_id", "user_id"]), rd("insurance_claims"), rd("doctors")
    checks = []
    with TestClient(app) as c:
        from server import auth, store
        store.init()
        auth.seed()
        admin = store.row("SELECT user_id FROM users WHERE role='admin' AND status='active' ORDER BY user_id LIMIT 1")
        token = secrets.token_urlsafe(32)          # short-lived internal session for this read-only check (no password needed)
        now = time.time()
        store.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?)", (hashlib.sha256(token.encode()).hexdigest(), admin["user_id"], now, now, now + 600,
                                                                     "verify_analytics", "script"))
        c.cookies.set(auth.COOKIE, token)
        try:
            checks += run_checks(c, rd, pi, mh, adm, srg, mort, labs, bill, rx, claims, docs)
        finally:
            store.execute("DELETE FROM sessions WHERE token_hash=?", (hashlib.sha256(token.encode()).hexdigest(),))
    return report(checks)


def run_checks(c, rd, pi, mh, adm, srg, mort, labs, bill, rx, claims, docs) -> list:
    checks = []
    if True:
        d = c.get("/api/dashboard/overview").json()
        card = {x["key"]: x["value"] for x in d["cards"]}
        checks += [("Total patients", card["patients"], len(pi)), ("Active", card["active"], (pi.patient_status == "Active").sum()),
                   ("Inactive", card["inactive"], (pi.patient_status == "Inactive").sum()), ("Deceased", card["deceased"], (pi.patient_status == "Deceased").sum()),
                   ("Visits", card["visits"], len(mh)), ("Doctors", card["doctors"], len(docs)), ("Admissions", card["admissions"], len(adm)),
                   ("Surgeries", card["surgeries"], len(srg))]
        cw = d["comparison_window"]["current"]
        checks.append(("Visits last 12 months", next(x for x in d["cards"] if x["key"] == "visits")["compare"]["last_12_months"],
                       ((mh.visit_date >= cw[0]) & (mh.visit_date <= cw[1])).sum()))
        demo = c.get("/api/analytics/demographics").json()
        g = {k: v for k, v in zip(demo["charts"][0]["labels"], demo["charts"][0]["datasets"][0]["data"])}
        for sex in ("Male", "Female", "Other"):
            checks.append((f"Gender {sex}", g.get(sex, 0), (pi.gender == sex).sum()))
        ages = dict(zip(demo["charts"][1]["labels"], demo["charts"][1]["datasets"][0]["data"]))
        a = pi.age.astype(int)
        checks.append(("Age 20-35", ages["20-35 (Young adults)"], ((a >= 20) & (a <= 35)).sum()))
        checks.append(("Age 66+", ages["66+ (Senior citizens)"], (a >= 66).sum()))
        v25 = c.get("/api/analytics/visits", params={"date_from": "2025-01-01", "date_to": "2025-12-31"}).json()
        kv = {k["label"]: k["value"] for k in v25["kpis"]}
        m25 = mh[(mh.visit_date >= "2025-01-01") & (mh.visit_date <= "2025-12-31")]
        checks += [("2025 encounters", kv["Total encounters"], len(m25)), ("2025 unique patients", kv["Unique patients"], m25.user_id.nunique())]
        ipd = m25.visit_type.isin(["Emergency Admission", "Elective Admission", "Maternity Admission", "Day Care"])
        checks += [("2025 IPD", kv["IPD (admission) encounters"], ipd.sum()), ("2025 Emergency", kv["Emergency visits"], (m25.visit_type == "Emergency").sum())]
        firsts = mh.groupby("user_id").visit_date.min()
        checks.append(("2025 first-time visits", kv["First-time visits"], (m25.visit_date.values == m25.user_id.map(firsts).values).sum()))
        reg = c.get("/api/analytics/registrations", params={"date_from": "2025-01-01", "date_to": "2025-12-31"}).json()
        checks.append(("2025 registrations", reg["kpis"][0]["value"], pi.registration_date.str.startswith("2025").sum()))
        dep = c.get("/api/analytics/departments").json()
        dv = dict(zip(dep["charts"][0]["labels"], dep["charts"][0]["datasets"][0]["data"]))
        checks.append(("Cardiology visits", dv["Cardiology"], (mh.department == "Cardiology").sum()))
        dz = c.get("/api/analytics/diseases").json()
        top = dz["charts"][0]
        code = top["keys"][0]
        checks.append((f"Top disease unique patients ({code})", top["datasets"][0]["data"][0], mh[mh.diagnosis_code == code].user_id.nunique()))
        checks.append((f"Top disease records ({code})", top["datasets"][1]["data"][0], (mh.diagnosis_code == code).sum()))
        ad = c.get("/api/analytics/admissions").json()
        ady = dict(zip(ad["charts"][0]["labels"], ad["charts"][0]["datasets"][0]["data"]))
        checks.append(("Admissions 2024", ady["2024"], adm.admission_date.str.startswith("2024").sum()))
        lb = c.get("/api/analytics/labs").json()
        checks.append(("Lab reports", lb["kpis"][0]["value"], labs.report_id.nunique()))
        mo = c.get("/api/analytics/mortality").json()
        checks.append(("Deaths", mo["kpis"][0]["value"], len(mort)))
        md = c.get("/api/analytics/medications").json()
        checks += [("Prescriptions", md["kpis"][0]["value"], len(rx)), ("Patients with prescriptions", md["kpis"][1]["value"], rx.user_id.nunique())]
        fi = c.get("/api/analytics/finance").json()
        fk = {k["label"]: k["value"] for k in fi["kpis"]}
        checks += [("Total billed", fk["Total billed"], round(bill.gross_amount.astype(float).sum())),
                   ("Collected", fk["Collected from patients"], round(bill.amount_paid.astype(float).sum())),
                   ("Outstanding", fk["Outstanding balance"], round(bill.outstanding_balance.astype(float).sum()))]
        cl = dict(zip(fi["charts"][4]["labels"], fi["charts"][4]["datasets"][0]["data"]))
        checks.append(("Rejected claims", cl.get("Rejected", 0), (claims.claim_status == "Rejected").sum()))
        pts = c.get("/api/patients", params={"gender": "Female", "min_age": 60, "status": "Active", "page_size": 1}).json()
        checks.append(("Patients: female, 60+, active", pts["total"], ((pi.gender == "Female") & (a >= 60) & (pi.patient_status == "Active")).sum()))
    return checks


def report(checks: list) -> int:
    bad = 0
    for name, got, exp in checks:
        ok = int(got) == int(exp)
        bad += not ok
        print(f"{'PASS' if ok else 'FAIL'}  {name:42s} api={got!s:>12}  csv={int(exp)!s:>12}")
    print(f"\n{len(checks) - bad}/{len(checks)} checks passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
