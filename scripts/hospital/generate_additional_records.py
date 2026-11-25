"""Vital signs, imaging, procedures, referrals, billing, insurance claims, vaccinations, clinical notes."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from faker import Faker

from . import config
from .catalog_clinical import IMAGING, IMAGING_ABNORMAL, PROCEDURES, VACCINE_ROUTE
from .generate_doctors import DOCTORS, employed, staff_for
from .util import Counter, age_label, inflation_factor, write_csv, write_json

VITALS: list[list] = []
IMAGING_ROWS: list[list] = []
PROC_ROWS: list[list] = []
REFERRALS: list[list] = []
BILLS: list[list] = []
CLAIMS: list[list] = []
VACCINES: list[list] = []
NOTES: list[dict] = []

_vit, _img, _proc, _ref = Counter("VS", 9), Counter("IMG", 8), Counter("PRC", 8), Counter("REF", 7)
_inv, _clm, _vac, _note = Counter("INV", 8), Counter("CLM", 7), Counter("VAC", 8), Counter("CN", 8)
_fake = Faker("en_IN")
_fake.seed_instance(config.SEED + 7)

VIT_COLS = ["vital_id", "user_id", "encounter_id", "recorded_at", "systolic_bp", "diastolic_bp", "blood_pressure", "heart_rate", "temperature_c",
            "respiratory_rate", "oxygen_saturation", "weight_kg", "height_cm", "bmi", "pain_score", "context", "recorded_by_staff_id"]
IMG_COLS = ["imaging_id", "user_id", "encounter_id", "study_date", "modality", "body_part", "study_name", "indication", "findings", "impression",
            "radiologist_id", "technician_staff_id", "report_status"]
PROC_COLS = ["procedure_id", "user_id", "encounter_id", "procedure_date", "procedure_code", "procedure_name", "department", "performed_by",
             "indication", "outcome", "notes"]
REF_COLS = ["referral_id", "user_id", "encounter_id", "referral_date", "from_department", "from_doctor_id", "to_department", "to_doctor_id",
            "reason", "priority", "referral_status", "appointment_encounter_id", "appointment_date"]
BILL_COLS = ["invoice_id", "user_id", "encounter_id", "admission_id", "invoice_date", "services", "consultation_charges", "lab_charges",
             "imaging_charges", "procedure_charges", "pharmacy_charges", "room_charges", "icu_charges", "surgery_charges", "ot_charges",
             "anesthesia_charges", "vaccination_charges", "other_charges", "gross_amount", "discount", "insurance_covered", "patient_payable",
             "amount_paid", "outstanding_balance", "payment_status", "payment_method", "claim_id"]
CLAIM_COLS = ["claim_id", "user_id", "admission_id", "encounter_id", "invoice_id", "insurance_provider", "insurance_policy_id", "claim_type",
              "claim_date", "claimed_amount", "approved_amount", "claim_status", "rejection_reason", "settlement_date", "tpa_coordinator_note"]
VAC_COLS = ["vaccination_id", "user_id", "encounter_id", "vaccine_name", "dose", "vaccination_date", "age_at_vaccination", "route_site",
            "batch_number", "administered_by_staff_id", "source", "adverse_event"]


def add_vitals(enc: dict, v: dict, context: str, when: datetime, rng) -> None:
    VITALS.append([_vit.next(), enc["user_id"], enc["encounter_id"], when.strftime("%Y-%m-%d %H:%M"), v["sbp"], v["dbp"], f"{v['sbp']}/{v['dbp']}",
                   v["hr"], v["temp"], v["rr"], v["spo2"], v["weight"], v["height"], v["bmi"], v.get("pain", 0), context,
                   staff_for("nurse", when.date(), rng)])


def _radiologist(d: date, rng) -> str:
    c = [x for x in DOCTORS if x["department"] == "Radiology" and employed(x, d)]
    return rng.choice(c)["doctor_id"] if c else ""


def add_imaging(enc: dict, code: str, dx_key: str, indication: str, rng, d: date | None = None) -> tuple[str, str]:
    mod, part, study, nf, ni, _price = IMAGING[code]
    d = d or enc["date"]
    find, imp = IMAGING_ABNORMAL.get((code, dx_key), (nf, ni))
    if (code, dx_key) not in IMAGING_ABNORMAL and rng.random() < 0.08:
        find, imp = nf.replace(".", "; minor incidental degenerative change.", 1), ni.replace("Normal", "Essentially normal")
    IMAGING_ROWS.append([_img.next(), enc["user_id"], enc["encounter_id"], d.isoformat(), mod, part, study, indication, find, imp,
                         _radiologist(d, rng), staff_for("radiology", d, rng), "Final"])
    return study, imp


def add_procedure(enc: dict, code: str, indication: str, rng, d: date | None = None, notes: str = "", outcome: str | None = None) -> str:
    name, dept, role, default_outcome, _price = PROCEDURES[code]
    d = d or enc["date"]
    if role == "doctor":
        by = enc["doctor_id"]
    else:
        key = {"technician": {"ECG": "ecg", "HOLTER": "ecg", "HD": "dialysis", "PHYSIO": "physio", "PFT": "ecg", "PSG": "ecg", "NCV": "ecg",
                              "EEG": "ecg", "AUDIOMETRY": "ecg", "TONOMETRY": "nurse"}.get(code, "nurse"), "nurse": "nurse"}[role]
        by = staff_for(key, d, rng) or enc["doctor_id"]
    PROC_ROWS.append([_proc.next(), enc["user_id"], enc["encounter_id"], d.isoformat(), code, name, dept, by, indication, outcome or default_outcome, notes])
    return name


def add_referral(src: dict, dst: dict | None, to_dept: str, reason: str, priority: str, status: str, to_doctor: str = "") -> None:
    REFERRALS.append([_ref.next(), src["user_id"], src["encounter_id"], src["date"].isoformat(), src["department"], src["doctor_id"], to_dept,
                      dst["doctor_id"] if dst else to_doctor, reason, priority, status, dst["encounter_id"] if dst else "",
                      dst["date"].isoformat() if dst else ""])


def _pay_method(d: date, rng, insured_cashless: bool) -> str:
    if insured_cashless:
        return "Insurance (cashless) + " + rng.choice(["UPI", "Card", "Cash"] if d >= config.UPI_AVAILABLE_FROM else ["Cash", "Card"])
    opts = ["Cash", "Debit/Credit card", "Net banking"] + (["UPI", "UPI", "UPI"] if d >= config.UPI_AVAILABLE_FROM else ["Cheque"])
    return rng.choice(opts)


def add_bill(enc: dict, ch: dict, services: list[str], patient: dict, admission_id: str, rng) -> str:
    """Create an invoice; for insured inpatients also an insurance claim. Returns invoice id."""
    inv = _inv.next()
    gross = sum(ch.values())
    age_years = (enc["date"] - patient["dob"]).days / 365.25
    discount = round(ch.get("consultation", 0) * 0.10) if age_years >= 60 else 0
    insured = patient["insurance_provider"] != "Self-pay (no insurance)"
    claim_id, covered, status_txt = "", 0, None
    bill_date = enc.get("discharge_date") or enc["date"]
    if insured and admission_id:
        claim_id = _clm.next()
        days_since = (config.REFERENCE_DATE - bill_date).days
        r = rng.random()
        claimed = gross - discount
        if days_since < 50 and r < 0.45:
            st, approved, reason, settle = "Pending", 0, "", ""
        elif r < 0.09:
            st, approved = "Rejected", 0
            reason = rng.choice(["Pre-existing disease within waiting period", "Policy lapsed - premium not paid",
                                 "Non-disclosure of medical history at policy issue", "Treatment not covered under policy terms"])
            settle = (bill_date + timedelta(days=rng.randint(10, 40))).isoformat()
        elif r < 0.27:
            st, approved = "Partially Approved", round(claimed * rng.uniform(0.5, 0.85))
            reason = rng.choice(["Room rent above eligible limit - proportionate deduction", "Non-medical consumables not payable",
                                 "Sub-limit for this procedure applied"])
            settle = (bill_date + timedelta(days=rng.randint(10, 40))).isoformat()
        else:
            st, approved, reason = "Approved", round(claimed * rng.uniform(0.9, 0.98)), "Non-payable items (consumables) deducted" if rng.random() < 0.5 else ""
            settle = (bill_date + timedelta(days=rng.randint(7, 35))).isoformat()
        if settle and date.fromisoformat(settle) > config.REFERENCE_DATE:
            st, approved, reason, settle = "Pending", 0, "", ""
        covered = approved
        ctype = "Cashless" if rng.random() < 0.75 else "Reimbursement"
        CLAIMS.append([claim_id, patient["user_id"], admission_id, enc["encounter_id"], inv, patient["insurance_provider"], patient["policy_id"],
                       ctype, bill_date.isoformat(), claimed, approved, st, reason, settle,
                       "Pre-authorisation obtained at admission" if ctype == "Cashless" else "Patient paid and filed for reimbursement"])
        if ctype == "Reimbursement":
            covered = 0  # patient pays the hospital in full; insurer reimburses the patient
        status_txt = st
    payable = max(0, gross - discount - covered)
    days_since = (config.REFERENCE_DATE - bill_date).days
    if status_txt == "Pending":
        paid = round(payable * rng.uniform(0.2, 0.5))
        pstatus = "Partially paid - awaiting insurance settlement"
    elif days_since < 30 and rng.random() < 0.25:
        paid, pstatus = round(payable * rng.uniform(0, 0.6)), "Partially paid"
    elif rng.random() < 0.02:
        paid, pstatus = round(payable * rng.uniform(0.3, 0.8)), "Outstanding - written off after follow-up" if days_since > 365 else "Partially paid"
    else:
        paid, pstatus = payable, "Paid"
    if paid == 0 and payable > 0:
        pstatus = "Unpaid"
    if payable == 0:
        pstatus = "Settled by insurance"
    BILLS.append([inv, patient["user_id"], enc["encounter_id"], admission_id, bill_date.isoformat(), "; ".join(services),
                  ch.get("consultation", 0), ch.get("lab", 0), ch.get("imaging", 0), ch.get("procedure", 0), ch.get("pharmacy", 0), ch.get("room", 0),
                  ch.get("icu", 0), ch.get("surgery", 0), ch.get("ot", 0), ch.get("anesthesia", 0), ch.get("vaccination", 0), ch.get("other", 0),
                  gross, discount, covered, payable, paid, payable - paid, pstatus,
                  _pay_method(bill_date, rng, bool(claim_id) and covered > 0), claim_id])
    return inv


def add_vaccination(patient: dict, enc: dict | None, vaccine: str, dose: str, d: date, rng, source: str = "Hospital immunisation clinic") -> None:
    VACCINES.append([_vac.next(), patient["user_id"], enc["encounter_id"] if enc else "", vaccine, dose, d.isoformat(), age_label(patient["dob"], d),
                     VACCINE_ROUTE.get(vaccine, "Intramuscular"), _fake.bothify("??####").upper() if enc else "Not recorded (external)",
                     staff_for("nurse", d, rng) if enc else "", source,
                     rng.choice(["None", "None", "None", "None", "Mild fever (resolved)", "Local pain/swelling at injection site"]) if enc else "Not documented"])


def add_note(n: dict) -> None:
    NOTES.append({"note_id": _note.next(), **n})


def price(code_kind: str, base: int, d: date) -> int:
    return int(round(base * inflation_factor(d) / 10) * 10)


def write():
    write_csv(VITALS, VIT_COLS, "vital_signs.csv")
    write_csv(IMAGING_ROWS, IMG_COLS, "imaging_reports.csv")
    write_csv(PROC_ROWS, PROC_COLS, "patient_procedures.csv")
    write_csv(REFERRALS, REF_COLS, "referrals.csv")
    write_csv(BILLS, BILL_COLS, "billing_records.csv")
    write_csv(CLAIMS, CLAIM_COLS, "insurance_claims.csv")
    write_csv(VACCINES, VAC_COLS, "vaccination_records.csv")
    write_json(NOTES, "clinical_notes.json")
