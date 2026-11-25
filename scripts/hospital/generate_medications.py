"""Prescription history: per-patient medication manager with safety checks.

Rules (simplified, synthetic): allergies, kidney function (eGFR), asthma, pregnancy,
anticoagulant/antiplatelet combinations, ACE-inhibitor + ARB, triptans in vascular
disease, valproate in women of child-bearing age. Every prescription is linked to
the encounter and diagnosis that prompted it.
"""
from __future__ import annotations

from datetime import date, timedelta

from .catalog_diagnoses import DX
from .catalog_drugs import ACUTE_COURSES, DRUGS
from .util import Counter, write_csv

DRUGS.setdefault("pregabalin", dict(name="Pregabalin capsule", generic="Pregabalin", strength="75 mg", dosage="1 capsule", frequency="Once daily at night",
                                    route="Oral", side_effects="Dizziness, drowsiness, weight gain", instructions="Avoid driving if drowsy; dose adjusted in kidney disease",
                                    cls={"gabapentinoid"}))

ROWS: list[list] = []
_ids = Counter("RX", 8)
COLS = ["prescription_id", "user_id", "encounter_id", "medication_name", "generic_name", "strength", "dosage", "frequency", "route", "start_date",
        "end_date", "prescribed_by_doctor_id", "reason_for_prescription", "medication_status", "known_side_effects", "instructions", "status_reason"]

ALT = {  # replacement when a drug is not allowed
    "amoxicillin": "azithromycin", "amox_clav": "azithromycin", "aceclofenac": "paracetamol", "naproxen": "paracetamol",
    "metoprolol": "diltiazem", "propranolol": "flunarizine", "labetalol": "nifedipine", "metformin_500": "linagliptin",
    "metformin_1000": "linagliptin", "nitrofurantoin": "cefixime", "aspirin": "clopidogrel", "sumatriptan": "paracetamol",
    "valproate": "levetiracetam", "methotrexate": "hcq", "cefazolin": "clindamycin", "cefalexin": "clindamycin", "glimepiride": "linagliptin",
}


class MedManager:
    """Tracks one patient's active prescriptions across encounters."""

    def __init__(self, patient: dict):
        self.p = patient
        self.active: dict[str, list] = {}     # drug_key -> row
        self.given: set[tuple[str, str]] = set()   # (encounter_id, drug) - avoid duplicate courses in one visit
        self.allergy_classes = [(a["drug_class"], a["date"]) for a in patient["allergies"] if a["drug_class"]]

    # ---- state helpers -----------------------------------------------------
    def has_class(self, cls: str) -> bool:
        return any(cls in DRUGS[k]["cls"] for k in self.active)

    def allowed(self, key: str, d: date, st: dict) -> bool:
        cls = DRUGS[key]["cls"]
        for acls, adate in self.allergy_classes:
            if adate <= d and (acls in cls or (acls == "nsaid" and ("nsaid" in cls or "aspirin" in cls)) or (acls == "aspirin" and "aspirin" in cls)):
                return False
            if adate <= d and acls == "penicillin" and key == "cefazolin":
                return False
        egfr = st.get("egfr") or 95
        if "beta_blocker" in cls and st.get("asthma"):
            return False
        if ("nsaid" in cls) and (egfr < 45 or self.has_class("anticoagulant") or st.get("age", 30) >= 70 or st.get("pregnant")):
            return False
        if key.startswith("metformin") and egfr < 30:
            return False
        if cls & {"k_sparing", "methotrexate", "nitrofurantoin"} and egfr < 30:
            return False
        if "acei" in cls and self.has_class("arb") or "arb" in cls and self.has_class("acei"):
            return False
        if cls & {"acei", "arb", "statin", "methotrexate"} and st.get("pregnant"):
            return False
        if "triptan" in cls and st.get("vascular"):
            return False
        if "valproate" in cls and self.p["gender"] == "Female" and 12 <= st.get("age", 30) <= 50:
            return False
        if "aspirin" in cls and self.has_class("anticoagulant"):
            return False
        if "sulfonylurea" in cls and (st.get("age", 30) >= 75 or egfr < 45):
            return False
        return True

    def resolve(self, key: str, d: date, st: dict) -> str | None:
        seen = set()
        while key and key not in seen:
            if self.allowed(key, d, st):
                return key
            seen.add(key)
            key = ALT.get(key)
        return None

    # ---- actions -------------------------------------------------------------
    def start(self, key: str, enc: dict, reason_key: str, st: dict, days: int | None = None, strength: str | None = None,
              dosage: str | None = None, note: str = "") -> str | None:
        k = self.resolve(key, enc["date"], st)
        if not k:
            return None
        if k in self.active and days is None:
            return k  # already on it
        if days is not None and (enc["encounter_id"], k) in self.given:
            return k
        self.given.add((enc["encounter_id"], k))
        if k in self.active and days is not None:
            self.stop(k, enc["date"], "Completed", "Superseded by a new course")
        d = DRUGS[k]
        dx = DX[reason_key]
        end = enc["date"] + timedelta(days=days - 1) if days else None
        row = [_ids.next(), self.p["user_id"], enc["encounter_id"], d["name"], d["generic"], strength or d["strength"], dosage or d["dosage"],
               d["frequency"], d["route"], enc["date"].isoformat(), end.isoformat() if end else "", enc["doctor_id"],
               f"{dx['name']} ({dx['icd']})", "Completed" if end else "Active", d["side_effects"], d["instructions"],
               note or ("Substituted: " + DRUGS[key]["name"] + " not suitable for this patient" if k != key else "")]
        ROWS.append(row)
        if end is None:
            self.active[k] = row
        return k

    def stop(self, key: str, d: date, status: str, reason: str) -> None:
        row = self.active.pop(key, None)
        if row is None:
            return
        start = date.fromisoformat(row[9])
        row[10] = max(start, d).isoformat()
        row[13] = status
        row[16] = reason

    def stop_class(self, cls: str, d: date, status: str, reason: str) -> None:
        for k in [k for k in self.active if cls in DRUGS[k]["cls"]]:
            self.stop(k, d, status, reason)

    def course(self, dx_key: str, enc: dict, st: dict) -> list[str]:
        out = []
        for drug, days in ACUTE_COURSES.get(dx_key, []):
            k = self.start(drug, enc, dx_key, st, days=days)
            if k:
                out.append(k)
        return out

    def close_all(self, d: date, reason: str) -> None:
        for k in list(self.active):
            self.stop(k, d, "Discontinued", reason)

    def active_names(self) -> list[str]:
        return [f"{r[3]} {r[5]}" for r in self.active.values()]



# ---------------------------------------------------------------- chronic regimen rules
def chronic_start(m: MedManager, key: str, enc: dict, st: dict, rng) -> list[str]:
    """Initial chronic treatment for a newly diagnosed / newly registered chronic condition."""
    s = []

    def add(k, **kw):
        r = m.start(k, enc, key, st, **kw)
        if r:
            s.append(r)

    if key == "htn":
        if st.get("diabetic") or st.get("ckd"):
            add("telmisartan")
        elif rng.random() < 0.12 and not st.get("diabetic"):
            add("enalapril")
        else:
            add(rng.choice(["amlodipine", "telmisartan"]))
    elif key == "t2dm":
        add("metformin_500")
    elif key == "t1dm":
        add("insulin_glargine")
        add("insulin_aspart")
    elif key == "t2dm_neuro":
        add("pregabalin")
        add("methylcobalamin", days=90)
    elif key == "t2dm_renal":
        if not m.has_class("arb") and not m.has_class("acei"):
            add("telmisartan")
    elif key == "dyslipidemia":
        if not m.has_class("statin"):
            add("atorvastatin_10")
    elif key in ("cad", "mi"):
        if "atorvastatin_10" in m.active:
            m.stop("atorvastatin_10", enc["date"], "Changed", "Dose increased to atorvastatin 40 mg for coronary artery disease")
        add("atorvastatin_40")
        if not m.has_class("anticoagulant"):
            add("aspirin")
        if not m.has_class("beta_blocker"):
            add("metoprolol")
        add("nitroglycerin")
    elif key == "hf":
        add("furosemide")
        if (st.get("egfr") or 95) >= 30:
            add("spironolactone")
        if not m.has_class("beta_blocker") and not st.get("asthma"):
            add("carvedilol")
        if not m.has_class("arb") and not m.has_class("acei"):
            add("telmisartan")
    elif key == "af":
        if m.has_class("aspirin") and not st.get("recent_mi"):
            m.stop_class("aspirin", enc["date"], "Discontinued", "Stopped - started on oral anticoagulant (apixaban)")
        if not st.get("recent_mi"):
            add("apixaban")
        if not m.has_class("beta_blocker") and not m.has_class("ccb_rate"):
            add("metoprolol")
    elif key == "arrhythmia":
        if rng.random() < 0.4 and not m.has_class("beta_blocker"):
            add("metoprolol")
    elif key == "hypothyroid":
        add("levothyroxine", strength=rng.choice(["25 mcg", "50 mcg", "75 mcg"]))
    elif key == "hyperthyroid":
        add("carbimazole")
        add("propranolol", days=60)
    elif key == "pcos":
        add("metformin_500")
    elif key == "asthma":
        add("budesonide_formoterol")
        add("salbutamol_inh")
        if rng.random() < 0.3:
            add("montelukast")
    elif key == "copd":
        add("tiotropium")
        add("salbutamol_inh")
    elif key == "tb":
        add("hrze", days=60)
        r = m.resolve("hr", enc["date"], st)
        if r:  # continuation phase starts after 2 months
            row_enc = dict(enc, date=enc["date"] + timedelta(days=60))
            m.start("hr", row_enc, key, st, days=120)
    elif key == "allergic_rhinitis":
        add("fluticasone_nasal", days=30)
        add("levocetirizine", days=30)
    elif key == "gerd":
        add("pantoprazole")
    elif key == "hep_b":
        add("tenofovir")
    elif key == "fatty_liver":
        add("vitamin_e", days=90)
    elif key == "ibs":
        add("mebeverine", days=30)
    elif key == "cirrhosis":
        add("lactulose")
        add("rifaximin")
    elif key == "migraine":
        add("propranolol")
        add("sumatriptan")
    elif key == "epilepsy":
        add("valproate" if rng.random() < 0.5 else "levetiracetam")
    elif key == "parkinsons":
        add("levodopa_carbidopa")
    elif key == "alzheimers":
        add("donepezil")
    elif key == "oa_knee":
        add("paracetamol", days=30)
        add("diclofenac_gel", days=30)
    elif key == "ra":
        add("methotrexate")
        add("folic_acid", strength="5 mg", dosage="1 tablet once weekly (day after methotrexate)")
        add("hcq")
    elif key == "osteoporosis":
        add("alendronate")
        add("calcium_d3")
    elif key in ("cervical_spondylosis", "frozen_shoulder"):
        add("aceclofenac", days=5)
        add("thiocolchicoside", days=5)
    elif key in ("ckd3", "ckd4", "ckd5"):
        if not m.has_class("arb") and not m.has_class("acei") and (st.get("egfr") or 50) >= 25:
            add("telmisartan")
        if key in ("ckd4", "ckd5"):
            m.stop_class("metformin", enc["date"], "Discontinued", "Stopped - eGFR below 30 (contraindicated)")
            m.stop_class("sulfonylurea", enc["date"], "Discontinued", "Stopped - hypoglycaemia risk in advanced CKD")
            m.stop_class("k_sparing", enc["date"], "Discontinued", "Stopped - hyperkalaemia risk in advanced CKD")
            if st.get("diabetic") and not m.has_class("dpp4"):
                add("linagliptin")
            add("sodium_bicarb")
            add("calcium_d3")
            add("furosemide")
        if key == "ckd5":
            add("erythropoietin")
    elif key == "bph":
        add("tamsulosin")
    elif key == "ca_breast":
        add("tamoxifen" if st.get("age", 50) < 50 else "letrozole")
    elif key == "ca_prostate":
        add("bicalutamide")
    elif key in ("ca_lung", "ca_colon", "ca_oral", "ca_cervix", "all", "aml"):
        add("ondansetron", days=30)
    elif key == "gad":
        add("escitalopram")
    elif key == "depression":
        add(rng.choice(["escitalopram", "sertraline"]))
    elif key == "bipolar":
        add("quetiapine")
    elif key == "insomnia":
        add("melatonin", days=30)
    elif key == "alcohol_dep":
        add("naltrexone")
        add("thiamine")
    elif key == "atopic_derm":
        add("emollient")
        add("mometasone", days=14)
    elif key == "psoriasis":
        add("clobetasol", days=14)
        add("emollient")
    elif key == "glaucoma":
        add("latanoprost")
    elif key == "sinusitis":
        add("fluticasone_nasal", days=60)
    elif key == "thalassemia":
        add("deferasirox")
        add("folic_acid")
    elif key == "sickle_cell":
        add("hydroxyurea")
        add("folic_acid")
    elif key == "sle":
        add("hcq")
        add("prednisolone", strength="5 mg", dosage="1 tablet")
    elif key == "myasthenia":
        add("pyridostigmine")
    elif key == "ms":
        add("interferon_beta")
    elif key == "wilson":
        add("zinc_acetate")
    elif key == "adhd":
        add("methylphenidate")
    elif key == "fibroid":
        if st.get("anemic"):
            add("ferrous_sulfate", days=90)
    return s


def chronic_adjust(m: MedManager, key: str, enc: dict, st: dict, rng) -> str:
    """Follow-up adjustments driven by the measured state. Returns a short treatment-change note."""
    note = ""
    if key in ("t2dm", "t2dm_neuro", "t2dm_renal", "t2dm_eye") and st.get("hba1c_high"):
        if "metformin_500" in m.active and m.allowed("metformin_1000", enc["date"], st):
            m.stop("metformin_500", enc["date"], "Changed", "Dose increased to metformin 1000 mg (HbA1c above target)")
            m.start("metformin_1000", enc, "t2dm", st)
            note = "Metformin dose increased"
        elif not m.has_class("sulfonylurea") and not m.has_class("dpp4") and m.allowed("glimepiride", enc["date"], st):
            m.start("glimepiride", enc, "t2dm", st)
            note = "Glimepiride added"
        elif not m.has_class("dpp4"):
            m.start("sitagliptin" if (st.get("egfr") or 90) >= 45 else "linagliptin", enc, "t2dm", st)
            note = "DPP-4 inhibitor added"
        elif not m.has_class("insulin"):
            m.start("insulin_glargine", enc, "t2dm", st)
            note = "Basal insulin (glargine) started"
        else:
            note = "Insulin dose titrated"
        st["intensified"] = True
    elif key == "htn" and st.get("bp_high"):
        if not m.has_class("ccb") and not m.has_class("ccb_rate"):
            m.start("amlodipine", enc, "htn", st)
            note = "Amlodipine added"
        elif not m.has_class("arb") and not m.has_class("acei"):
            m.start("telmisartan", enc, "htn", st)
            note = "Telmisartan added"
        elif not m.has_class("thiazide") and not st.get("ckd"):
            m.start("hctz", enc, "htn", st)
            note = "Hydrochlorothiazide added"
        else:
            note = "Antihypertensive doses optimised"
    elif key == "htn" and "enalapril" in m.active and rng.random() < 0.35:
        m.stop("enalapril", enc["date"], "Discontinued", "Stopped due to persistent dry cough (ACE-inhibitor side effect)")
        m.start("telmisartan", enc, "htn", st)
        note = "Enalapril switched to telmisartan because of dry cough"
    elif key == "hypothyroid" and st.get("tsh_off"):
        old = m.active.get("levothyroxine")
        if old:
            cur = old[5]
            new = {"25 mcg": "50 mcg", "50 mcg": "75 mcg", "75 mcg": "100 mcg", "100 mcg": "125 mcg"}.get(cur, "100 mcg")
            m.stop("levothyroxine", enc["date"], "Changed", f"Dose increased from {cur} to {new} (TSH above range)")
            m.start("levothyroxine", enc, "hypothyroid", st, strength=new)
            note = f"Levothyroxine increased to {new}"
    elif key in ("ckd4", "ckd5") and m.has_class("metformin"):
        m.stop_class("metformin", enc["date"], "Discontinued", "Stopped - eGFR below 30 (contraindicated)")
        note = "Metformin stopped (eGFR < 30)"
    elif key in ("allergic_rhinitis", "ibs", "insomnia", "oa_knee", "cervical_spondylosis", "frozen_shoulder", "fatty_liver", "sinusitis", "atopic_derm", "psoriasis"):
        chronic_start(m, key, enc, st, rng)  # repeat symptomatic courses
    return note


def write():
    write_csv(ROWS, COLS, "medications.csv")
