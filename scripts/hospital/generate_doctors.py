"""Doctors (with weekly schedules and employment windows) and hospital staff."""
from __future__ import annotations

from datetime import date

from . import config, names
from .util import WEEKDAYS, rand_date, rng_for, write_csv

SPEC = {
    "General Medicine": [("Consultant Physician (Internal Medicine)", "MBBS, MD (General Medicine)", (500, 800))],
    "Cardiology": [("Interventional Cardiologist", "MBBS, MD (Medicine), DM (Cardiology)", (1000, 1500)),
                   ("Clinical Cardiologist", "MBBS, MD (Medicine), DM (Cardiology)", (900, 1300))],
    "Neurology": [("Neurologist", "MBBS, MD (Medicine), DM (Neurology)", (1000, 1500))],
    "Orthopedics": [("Orthopaedic & Joint Replacement Surgeon", "MBBS, MS (Orthopaedics)", (700, 1100)),
                    ("Orthopaedic Trauma Surgeon", "MBBS, MS (Orthopaedics), FNB (Trauma)", (700, 1000))],
    "Pediatrics": [("Paediatrician", "MBBS, MD (Paediatrics)", (600, 900)), ("Neonatologist", "MBBS, MD (Paediatrics), DM (Neonatology)", (800, 1200))],
    "Obstetrics & Gynecology": [("Obstetrician & Gynaecologist", "MBBS, MS (Obstetrics & Gynaecology)", (700, 1100))],
    "Dermatology": [("Dermatologist", "MBBS, MD (Dermatology, Venereology & Leprosy)", (600, 1000))],
    "Oncology": [("Surgical Oncologist", "MBBS, MS (General Surgery), MCh (Surgical Oncology)", (1200, 1800)),
                 ("Medical Oncologist", "MBBS, MD (Medicine), DM (Medical Oncology)", (1200, 1800))],
    "Gastroenterology": [("Gastroenterologist", "MBBS, MD (Medicine), DM (Gastroenterology)", (1000, 1500))],
    "Nephrology": [("Nephrologist", "MBBS, MD (Medicine), DM (Nephrology)", (1000, 1500))],
    "Pulmonology": [("Pulmonologist", "MBBS, MD (Respiratory Medicine)", (800, 1200))],
    "Psychiatry": [("Psychiatrist", "MBBS, MD (Psychiatry)", (900, 1500))],
    "General Surgery": [("General & Laparoscopic Surgeon", "MBBS, MS (General Surgery)", (700, 1100))],
    "Emergency Medicine": [("Emergency Physician", "MBBS, MD (Emergency Medicine)", (1000, 1000))],
    "Ophthalmology": [("Ophthalmologist (Cataract & Glaucoma)", "MBBS, MS (Ophthalmology)", (600, 900))],
    "ENT": [("ENT Surgeon", "MBBS, MS (Otorhinolaryngology)", (600, 900))],
    "Endocrinology": [("Endocrinologist", "MBBS, MD (Medicine), DM (Endocrinology)", (1000, 1500))],
    "Urology": [("Urologist", "MBBS, MS (General Surgery), MCh (Urology)", (1000, 1500))],
    "Cardiothoracic Surgery": [("Cardiothoracic & Vascular Surgeon", "MBBS, MS (General Surgery), MCh (CTVS)", (1200, 1800))],
    "Anesthesiology": [("Anaesthesiologist", "MBBS, MD (Anaesthesiology)", (800, 800))],
    "Radiology": [("Radiologist", "MBBS, MD (Radiodiagnosis)", (0, 0))],
}
OP_FEE = {
    "General Surgery": (40000, 120000), "Orthopedics": (60000, 250000), "Obstetrics & Gynecology": (35000, 120000),
    "Cardiology": (50000, 150000), "Cardiothoracic Surgery": (200000, 400000), "Ophthalmology": (15000, 40000),
    "ENT": (25000, 80000), "Oncology": (100000, 300000), "Urology": (50000, 180000), "Anesthesiology": (8000, 40000),
}
DAYS6 = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
DOCTORS: list[dict] = []
STAFF: list[dict] = []


def _dept_ot_days(dept: str) -> list[str]:
    days = []
    for t, v in config.THEATRES.items():
        if t == "OT-E":
            continue
        for d, dep in v["allocation"].items():
            if dep == dept and d not in days:
                days.append(d)
    return [d for d in WEEKDAYS if d in days]


def _fmt_inr(n: int) -> str:
    from .util import fmt_inr
    return fmt_inr(n)


def build_doctors() -> list[dict]:
    rng = rng_for("doctors")
    used = set()
    n = 0
    for dept in config.DEPARTMENTS:
        size = config.DEPARTMENT_SIZES[dept]
        specs = SPEC[dept]
        ot_days = _dept_ot_days(dept)
        for i in range(size):
            n += 1
            female = rng.random() < 0.42
            while True:
                fn = rng.choice(names.DOCTOR_FIRST_F if female else names.DOCTOR_FIRST_M)
                ln = rng.choice(names.DOCTOR_LAST)
                if (fn, ln) not in used:
                    used.add((fn, ln))
                    break
            spec, qual, fee_rng = specs[0] if (i % 2 == 0 or len(specs) == 1) else specs[1]
            anchor = i < 2  # two long-serving doctors per department guarantee coverage across 2006-2026
            joined = rand_date(rng, date(1996, 1, 1), date(2005, 12, 31)) if anchor else rand_date(rng, date(2004, 1, 1), date(2024, 6, 30))
            exp = config.REFERENCE_DATE.year - joined.year + rng.randint(3, 12)
            status, exit_date = "Active", ""
            if not anchor and rng.random() < 0.16:
                status = rng.choice(["Retired", "Resigned"])
                exit_date = rand_date(rng, max(joined, date(2009, 1, 1)), date(2025, 12, 31)).isoformat()
                if status == "Retired":
                    exp = max(exp, 30)
            surgical = dept in config.SURGICAL_DEPARTMENTS and not (dept == "Oncology" and "Medical" in spec) \
                and not (dept == "Cardiology" and "Clinical" in spec)
            # --- consultation days and hours
            if dept == "Emergency Medicine":
                cdays, cstart, cend, evening = WEEKDAYS[:], "00:00", "23:59", ""
            elif dept == "Anesthesiology":
                cdays, cstart, cend, evening = DAYS6[:], "10:00", "13:00", ""
            elif dept == "Radiology":
                cdays, cstart, cend, evening = DAYS6[:], "08:00", "20:00", ""
            else:
                if surgical and ot_days:
                    if anchor:
                        odays = ot_days[i::2] or ot_days[:1]
                    else:
                        odays = sorted(rng.sample(ot_days, k=min(len(ot_days), rng.randint(1, 3))), key=WEEKDAYS.index)
                    cdays = [d for d in DAYS6 if d not in odays] or ["Mon"]
                    if anchor:   # anchors also see patients on op-day evenings so every weekday has an OPD
                        pass
                else:
                    odays = []
                    pattern = rng.choice([DAYS6, ["Mon", "Tue", "Wed", "Thu", "Fri"], ["Mon", "Wed", "Fri"], ["Tue", "Thu", "Sat"],
                                          ["Mon", "Tue", "Thu", "Sat"], ["Mon", "Wed", "Thu", "Fri", "Sat"]])
                    cdays = DAYS6[:] if i == 0 else (["Mon", "Wed", "Fri", "Sat"] if i == 1 else list(pattern))
                cstart = rng.choice(["09:00", "09:30", "10:00", "10:30", "11:00"])
                cend = {"09:00": "13:00", "09:30": "13:30", "10:00": "14:00", "10:30": "14:00", "11:00": "15:00"}[cstart]
                evening = rng.choice(["16:00-18:00", "17:00-19:00", "17:30-20:00"]) if rng.random() < 0.4 else ""
                if dept == "Pediatrics" and i == 0:
                    cdays = WEEKDAYS[:]   # Sunday on-call paediatric OPD
            # --- operations
            if dept == "Anesthesiology":
                odays, ostart, oend = WEEKDAYS[:], "08:00", "20:00"
            elif surgical and dept != "Emergency Medicine":
                ostart = rng.choice(["08:00", "08:30", "09:00"])
                oend = {"08:00": "14:00", "08:30": "14:30", "09:00": "15:00"}[ostart]
            else:
                odays, ostart, oend = [], "", ""
            fee = 0 if fee_rng[0] == 0 else int(round(rng.randint(fee_rng[0], fee_rng[1]) / 50) * 50)
            if anchor and fee:
                fee = int(min(fee_rng[1] + 200, fee + 200))
            opfee = OP_FEE.get(dept) if (surgical or dept == "Anesthesiology") else None
            emergency = "Yes - 24x7 (shift-based)" if dept == "Emergency Medicine" else (
                "On-call for emergencies" if (surgical or dept in {"Cardiology", "Neurology", "Pediatrics", "Anesthesiology", "Pulmonology", "Nephrology", "General Medicine"}) and rng.random() < 0.75 else "No")
            DOCTORS.append(dict(
                doctor_id=f"DOC{n:04d}", doctor_name=f"Dr. {fn} {ln}", gender="Female" if female else "Male",
                specialization=spec, department=dept, qualification=qual, experience_years=exp,
                consultation_fee=fee, operation_fee_range=f"{_fmt_inr(opfee[0])} - {_fmt_inr(opfee[1])}" if opfee else "Not applicable",
                availability_days=", ".join(cdays), consultation_start_time=cstart, consultation_end_time=cend, evening_consultation=evening,
                operation_days=", ".join(odays) if odays else "", operation_start_time=ostart if odays else "", operation_end_time=oend if odays else "",
                emergency_availability=emergency, doctor_status=status, joining_date=joined.isoformat(), exit_date=exit_date,
                performs_surgery="Yes" if (surgical and odays) else "No",
            ))
    # Two current doctors on leave (affects future operation schedule only)
    active = [d for d in DOCTORS if d["doctor_status"] == "Active" and d["performs_surgery"] == "Yes" and d["joining_date"] >= "2006-01-01"]
    for d in rng.sample(active, 2):
        d["doctor_status"] = "On Leave"
    return DOCTORS


def employed(doc: dict, on: date) -> bool:
    if date.fromisoformat(doc["joining_date"]) > on:
        return False
    if doc["exit_date"] and date.fromisoformat(doc["exit_date"]) < on:
        return False
    return True


def by_department() -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for d in DOCTORS:
        out.setdefault(d["department"], []).append(d)
    return out


STAFF_ROLES = [
    ("Staff Nurse", 140, ["General Ward", "ICU", "Emergency", "OT", "Pediatrics", "Maternity", "OPD", "Dialysis Unit"], "GNM / B.Sc Nursing"),
    ("Nursing Supervisor", 16, ["Nursing Administration"], "B.Sc / M.Sc Nursing"),
    ("Laboratory Technician", 25, ["Laboratory"], "DMLT / B.Sc MLT"),
    ("Radiology Technician", 12, ["Radiology"], "Diploma in Radiography"),
    ("OT Technician", 15, ["Operation Theatre"], "Diploma in OT Technology"),
    ("Dialysis Technician", 6, ["Dialysis Unit"], "Diploma in Dialysis Technology"),
    ("Cardiac / ECG Technician", 6, ["Cardiology"], "Diploma in Cardiac Technology"),
    ("Physiotherapist", 8, ["Physiotherapy"], "BPT / MPT"),
    ("Pharmacist", 18, ["Pharmacy"], "D.Pharm / B.Pharm"),
    ("Receptionist", 20, ["Front Office"], "Graduate"),
    ("Billing Executive", 14, ["Billing"], "B.Com"),
    ("Insurance / TPA Coordinator", 6, ["Billing"], "Graduate + TPA certification"),
    ("Medical Records Officer", 8, ["Medical Records"], "Diploma in Health Information Management"),
    ("Dietitian", 4, ["Nutrition"], "M.Sc Nutrition"),
    ("Administrative Officer", 10, ["Administration"], "MBA (Hospital Administration)"),
    ("Housekeeping Supervisor", 6, ["Housekeeping"], "Graduate"),
    ("Ward Attendant", 6, ["General Ward"], "Higher Secondary"),
]


def build_staff() -> list[dict]:
    from faker import Faker

    rng = rng_for("staff")
    fake = Faker("en_IN")
    fake.seed_instance(config.SEED)
    pools = list(names.COMMUNITIES.values())
    n = 0
    for role, count, depts, qual in STAFF_ROLES:
        for i in range(count):
            n += 1
            pool = rng.choices(pools, weights=[5, 3, 1, 1, 1, 1, 1, 1, 1, 0.5, 1])[0]
            female = rng.random() < (0.85 if "Nurse" in role or role == "Receptionist" else 0.45)
            nm = f"{rng.choice(pool['f'] if female else pool['m'])} {rng.choice(pool['last'])}"
            anchor = i < max(2, count // 6)
            joined = rand_date(rng, date(1998, 1, 1), date(2005, 12, 31)) if anchor else rand_date(rng, date(2004, 1, 1), date(2025, 12, 31))
            status, exit_date = "Active", ""
            if not anchor and rng.random() < 0.22:
                status = "Resigned"
                exit_date = rand_date(rng, max(joined, date(2008, 1, 1)), date(2026, 6, 30)).isoformat()
            STAFF.append(dict(
                staff_id=f"STF{n:04d}", staff_name=nm, gender="Female" if female else "Male", role=role,
                department=rng.choice(depts), qualification=qual,
                shift=rng.choice(["Morning (07:00-15:00)", "Evening (15:00-23:00)", "Night (23:00-07:00)"]) if role in ("Staff Nurse", "Laboratory Technician", "Ward Attendant") else "General (09:00-17:00)",
                employee_code=fake.bothify("ARH-####-??").upper(), phone_number=f"+91 00{rng.randint(100, 999)} {rng.randint(10000, 99999)}",
                joining_date=joined.isoformat(), exit_date=exit_date, employment_status=status,
            ))
    return STAFF


def staff_for(role_kw: str, on: date, rng) -> str:
    cands = [s for s in _STAFF_BY_ROLE.get(role_kw, []) if date.fromisoformat(s["joining_date"]) <= on and (not s["exit_date"] or date.fromisoformat(s["exit_date"]) >= on)]
    return rng.choice(cands)["staff_id"] if cands else ""


_STAFF_BY_ROLE: dict[str, list[dict]] = {}


def index_staff():
    for s in STAFF:
        key = {"Staff Nurse": "nurse", "Laboratory Technician": "lab", "Radiology Technician": "radiology", "OT Technician": "ot",
               "Dialysis Technician": "dialysis", "Cardiac / ECG Technician": "ecg", "Physiotherapist": "physio", "Pharmacist": "pharmacist"}.get(s["role"])
        if key:
            _STAFF_BY_ROLE.setdefault(key, []).append(s)


def write():
    cols = list(DOCTORS[0].keys())
    write_csv([[d[c] for c in cols] for d in DOCTORS], cols, "doctors.csv")
    cols = list(STAFF[0].keys())
    write_csv([[s[c] for c in cols] for s in STAFF], cols, "staff.csv")
