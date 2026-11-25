"""Longitudinal patient-journey engine.

For each patient it plans a 20-year storyline (chronic diseases with progression,
acute illnesses, pregnancies, elective/emergency surgery, vaccinations, a death
chain for patients who die), resolves scheduling conflicts (no visit inside an
admission, OPD only on days a doctor of that department consults, nothing after
death), then turns every event into an encounter and its linked records
(vitals, labs, prescriptions, admissions, surgeries, imaging, procedures,
referrals, billing, claims, vaccinations, clinical notes).
"""
from __future__ import annotations

import heapq
import math
from datetime import date, datetime, timedelta

from . import config
from . import generate_additional_records as addl
from . import generate_admissions as adm
from . import generate_lab_reports as labs
from . import generate_medications as meds
from . import generate_surgeries as surg
from .catalog_clinical import CHILD_SCHEDULE, IMAGING, PROCEDURES, SURGERIES
from .catalog_diagnoses import ACUTE_POOL, CANCERS, CHRONIC_POOL, DX, RARE_POOL, eligible
from .catalog_drugs import DRUGS
from .catalog_labs import TEST_PRICE
from .generate_doctors import DOCTORS, by_department, employed
from .multilingual import LANG_NAME, STATEMENT_LANG, statement
from .util import Counter, add_years, age_on, inflation_factor, rand_date, rng_for, wd, weighted, write_csv

MH_ROWS: list[list] = []
MH_COLS = ["record_id", "user_id", "encounter_id", "visit_date", "age_at_visit", "visit_type", "department", "chief_complaint", "symptoms",
           "diagnosis", "diagnosis_code", "diagnosis_category", "disease_severity", "condition_status", "disease_onset_date", "pre_existing_condition",
           "previous_medical_history", "family_medical_history", "lifestyle_history", "allergies", "blood_pressure", "heart_rate", "temperature",
           "respiratory_rate", "oxygen_saturation", "weight", "height", "bmi", "clinical_notes", "doctor_id", "treatment_plan",
           "follow_up_required", "follow_up_date", "encounter_status", "admission_id"]
FAMILY_COL = MH_COLS.index("family_medical_history")
_enc_ids = Counter("ENC", 8)
_rec_ids = Counter("MH", 8)

DOCS_BY_DEPT: dict[str, list[dict]] = {}
SURGEONS: dict[str, list[dict]] = {}

EMERGENCY_KEYS = {"mi", "stroke", "tia", "asthma_exac", "copd_exac", "sepsis", "polytrauma", "snakebite", "concussion", "open_wound", "burn",
                  "dog_bite", "fracture_hip", "fracture_tibia", "appendicitis", "cholecystitis", "pancreatitis", "aki", "febrile_seizure"}
INFECTION = {"malaria_vivax": "malaria_v", "malaria_falc": "malaria_f", "dengue": "dengue", "typhoid": "typhoid", "covid": "covid",
             "viral_fever": "viral", "pneumonia": "bacterial", "uti": "uti", "sepsis": "sepsis", "tb": "tb", "cellulitis": "bacterial",
             "copd_exac": "bacterial", "bronchitis": "viral", "urti": "viral", "tonsillitis": "bacterial", "otitis_media": "bacterial",
             "gastroenteritis": "viral", "rotavirus": "viral", "hep_a": "viral", "chickenpox": "viral", "measles": "viral", "bronchiolitis": "viral"}
FEVER = {"malaria_vivax", "malaria_falc", "dengue", "typhoid", "covid", "viral_fever", "pneumonia", "sepsis", "tb", "cellulitis", "urti",
         "tonsillitis", "otitis_media", "chickenpox", "measles", "bronchiolitis", "febrile_seizure", "appendicitis", "cholecystitis", "hep_a", "copd_exac"}
RESP_DISTRESS = {"pneumonia": (88, 93), "copd_exac": (84, 91), "asthma_exac": (87, 93), "covid": (86, 95), "sepsis": (88, 94), "hf": (90, 95),
                 "bronchiolitis": (89, 94), "ca_lung": (91, 95), "polytrauma": (90, 96)}
PEDIATRIC_DEPTS = {"General Medicine", "Pulmonology", "Gastroenterology", "Endocrinology", "Nephrology"}
OPD_KINDS = {"initial", "known_case", "followup", "review", "postop", "postnatal", "checkup", "antenatal", "referral_src", "preop",
             "complication", "resolution", "well_child", "vax"}
ELECTIVE_AFTER = {  # chronic/acute key -> (surgery key, probability, (min_days, max_days) after diagnosis)
    "cataract": ("cataract", 0.85, (30, 365)), "oa_knee": ("tkr", 0.30, (720, 2200)), "gallstones": ("lap_chole", 0.65, (30, 120)),
    "hernia": ("hernia_repair", 0.80, (30, 120)), "hemorrhoids": ("hemorrhoidectomy", 0.20, (30, 180)), "bph": ("turp", 0.18, (365, 1800)),
    "fibroid": ("hysterectomy", 0.40, (90, 365)), "dns": ("septoplasty", 0.35, (30, 180)), "sinusitis": ("fess", 0.10, (365, 1100)),
    "tonsillitis": ("tonsillectomy", 0.06, (30, 180)), "kidney_stone": ("pcnl", 0.25, (7, 60)),
    "ca_breast": ("mastectomy", 0.85, (21, 60)), "ca_lung": ("lobectomy", 0.25, (21, 60)), "ca_prostate": ("prostatectomy", 0.35, (30, 75)),
    "ca_colon": ("hemicolectomy", 0.75, (14, 45)), "ca_oral": ("wle_oral", 0.65, (21, 50)), "ca_cervix": ("radical_hysterectomy", 0.40, (21, 60)),
}
EMERGENCY_SURGERY = {"appendicitis": "appendectomy", "cholecystitis": "lap_chole", "fracture_hip": "hip_fix", "fracture_tibia": "tibia_nail",
                     "fracture_radius": "orif_radius", "mi": "ptca", "polytrauma": "ex_lap", "delivery_cs": "lscs"}
WARD = {"General ward": 2000, "Semi-private room": 3500, "Private room": 6000}
ICU_RATE, NURSING_RATE = 12000, 800


def init_indexes():
    DOCS_BY_DEPT.update(by_department())
    for d in DOCTORS:
        if d["performs_surgery"] == "Yes":
            SURGEONS.setdefault(d["department"], []).append(d)


def opd_ok(dept: str, d: date) -> bool:
    day = wd(d)
    return any(employed(x, d) and day in x["availability_days"].split(", ") for x in DOCS_BY_DEPT.get(dept, []))


def pick_doctor(dept: str, d: date, rng, opd: bool, prefer: str | None = None) -> dict:
    day = wd(d)
    cands = [x for x in DOCS_BY_DEPT.get(dept, []) if employed(x, d) and (not opd or day in x["availability_days"].split(", "))]
    if not cands:
        cands = [x for x in DOCS_BY_DEPT.get(dept, []) if employed(x, d)]
    for c in cands:
        if c["doctor_id"] == prefer:
            return c
    return rng.choice(cands)


def pick_surgeon(dept: str, d: date, rng, emergency: bool) -> dict | None:
    c = [x for x in SURGEONS.get(dept, []) if employed(x, d) and (emergency or wd(d) in x["operation_days"].split(", "))]
    return rng.choice(c) if c else None


class Journey:
    def __init__(self, p: dict):
        self.p = p
        self.rng = rng_for("journey:" + p["user_id"])
        self.dob = p["dob"]
        self.start = p["reg_date"]
        self.end = min(p["death_date"] or config.REFERENCE_DATE, config.REFERENCE_DATE)
        self.events: list[dict] = []
        self.cond: dict[str, dict] = {}
        self.pregnancies: list[tuple[date, date]] = []
        self.external_vax: list[tuple] = []
        self.death_event: dict | None = None
        self.a1c = dict(base=self.rng.uniform(6.2, 7.4), peak=self.rng.uniform(7.9, 10.8), last=None, drift=self.rng.uniform(0.15, 0.45))
        self.ldl_base = self.rng.uniform(95, 150)
        self.egfr_base = self.rng.uniform(-6, 6)
        self.prefs: dict[str, str] = {}   # department -> doctor_id (continuity of care)

    # ---------------------------------------------------------------- helpers
    def age(self, d: date) -> float:
        return (d - self.dob).days / 365.25

    def ev(self, d: date, key: str, kind: str, **kw) -> dict:
        e = dict(date=d, key=key, kind=kind, admit=False, los=0, icu=False, surgery=None, elective=False, emergency=False, fatal=False,
                 attach=[], vaccines=[], link=None)
        e.update(kw)
        self.events.append(e)
        return e

    def active(self, key: str, d: date) -> bool:
        c = self.cond.get(key)
        return bool(c and c["onset"] <= d and (c["resolved"] is None or c["resolved"] > d))

    def active_any(self, keys, d: date) -> bool:
        return any(self.active(k, d) for k in keys)

    def rand_in(self, lo: date, hi: date) -> date:
        return rand_date(self.rng, lo, hi)

    # ---------------------------------------------------------------- planning
    def plan(self):
        p, rng = self.p, self.rng
        if self.start >= self.end:
            self.start = self.end - timedelta(days=1) if self.end > self.dob else self.end
        lo, hi = config.VISIT_TARGETS[p["profile"]]
        window = max(1, (self.end - self.start).days)
        self.target = min(rng.randint(lo, hi), 1 + window // 25)

        if p["born_here"]:
            self.ev(self.dob, "newborn", "newborn", vaccines=[(v, dlab) for v, dlab, due in CHILD_SCHEDULE if due == 0])
            if rng.random() < 0.15 and self.dob + timedelta(days=3) < self.end:
                adm_j = rng.random() < 0.6
                self.ev(self.dob + timedelta(days=rng.randint(2, 4)), "neonatal_jaundice", "acute", admit=adm_j, los=rng.randint(1, 3) if adm_j else 0)
        self.plan_child_vaccines()
        if p["gender"] == "Female":
            self.plan_pregnancies()
        if p["death_date"]:
            self.plan_death_chain()
        self.plan_chronic()
        self.plan_acute()
        self.plan_vaccines_adult()
        self.plan_followups()
        n = 0
        for e in list(self.events):
            if e.get("referral_from_gm"):
                d0 = e["date"] - timedelta(days=rng.randint(3, 30))
                if d0 >= self.start:
                    n += 1
                    link = f"L{n}"
                    self.ev(d0, e["key"], "referral_src", link=link)
                    e["link_target"] = link
                    c = self.cond.get(e["key"])
                    if c:   # suspected from the referral visit onwards (drives prescribing safety)
                        c["onset"] = min(c["onset"], d0)

    def plan_child_vaccines(self):
        p = self.p
        if self.dob < config.HISTORY_START:
            return
        groups: dict[int, list] = {}
        for v, dose, due in CHILD_SCHEDULE:
            if due == 0 and p["born_here"]:
                continue
            groups.setdefault(due, []).append((v, dose))
        early = self.start <= self.dob + timedelta(days=60)
        for due, vs in sorted(groups.items()):
            d = self.dob + timedelta(days=due + self.rng.randint(0, 10))
            if d >= self.end or d > config.REFERENCE_DATE:
                break
            if early and d >= self.start:
                self.ev(d, "well_child", "well_child", vaccines=vs)
            elif d < self.start:
                for v, dose in vs:
                    self.external_vax.append((v, dose, d))

    def plan_pregnancies(self):
        rng, p = self.rng, self.p
        deliveries = [c["dob"] for c in p.get("deliveries", [])]
        if p["profile"] != "one_time":
            for _ in range(rng.choices([0, 1, 2], weights=[0.72, 0.2, 0.08])[0]):
                lo = max(self.start + timedelta(days=120), add_years(self.dob, 20))
                hi = min(self.end - timedelta(days=60), add_years(self.dob, 40), config.REFERENCE_DATE - timedelta(days=30))
                if hi <= lo:
                    break
                d = self.rand_in(lo, hi)
                if all(abs((d - x).days) > 730 for x in deliveries):
                    deliveries.append(d)
        for D in sorted(deliveries):
            if D >= self.end:
                continue
            C = D - timedelta(days=270)
            self.pregnancies.append((C, D))
            gdm = rng.random() < 0.09 and self.age(D) >= 22
            pre = rng.random() < 0.06
            first = True
            for off in (240, 180, 120, 60, 20):
                d = D - timedelta(days=off + rng.randint(-5, 5))
                if d < self.start or d >= self.end:
                    continue
                key = "gdm" if gdm and off <= 120 else "pregnancy"
                kind = "initial" if (gdm and off == 120) else "antenatal"
                self.ev(d, key, kind, antenatal_first=first, ga_weeks=(270 - off) // 7, pregnancy=(C, D))
                first = False
            if pre and D - timedelta(days=30) >= self.start:
                a = rng.random() < 0.6
                self.ev(D - timedelta(days=rng.randint(20, 35)), "preeclampsia", "acute", admit=a, los=rng.randint(2, 5) if a else 0, emergency=a,
                        pregnancy=(C, D))
            cs = rng.random() < (0.6 if (gdm or pre or self.age(D) > 35) else 0.33)
            key = "delivery_cs" if cs else "delivery_normal"
            los = rng.randint(*DX[key]["los"])
            e = self.ev(D, key, "delivery", admit=True, los=los, emergency=True, surgery="lscs" if cs else None, pregnancy=(C, D))
            if D + timedelta(days=50) < self.end:
                e["attach"].append((rng.randint(35, 45), "postnatal", "pregnancy"))
            self.cond.setdefault("_pregnancy_" + D.isoformat(), dict(onset=C, first=C, resolved=D))

    def _chronic_weight(self, key: str, d: date) -> float:
        p = self.p
        w = DX[key]["weight"]
        if key in p["family_keys"]:
            w *= 3
        bmi = p["bmi_base"]
        if bmi >= 30 and key in ("t2dm", "htn", "oa_knee", "sleep_apnea", "fatty_liver", "dyslipidemia", "obesity", "gerd"):
            w *= 2.5
        if p["smoking"] != "Never" and key in ("copd",):
            w *= 6
        if p["smoking"] == "Never" and key == "copd":
            w *= 0.25
        if p["alcohol"] == "Regular" and key in ("alcohol_dep", "fatty_liver", "gerd"):
            w *= 4
        if p["alcohol"] == "None" and key == "alcohol_dep":
            w = 0
        if p["gender"] == "Female" and key in ("hypothyroid", "migraine", "ra", "osteoporosis", "gad", "depression", "ibs"):
            w *= 2.5
        a = self.age(d)
        if a < 14 and key in ("asthma", "atopic_derm", "epilepsy", "allergic_rhinitis", "myopia", "adhd", "t1dm"):
            w *= 3
        if a > 60 and key in ("htn", "t2dm", "cataract", "oa_knee", "bph", "hearing_loss", "glaucoma", "parkinsons", "alzheimers", "af", "osteoporosis"):
            w *= 2
        return w

    def add_chronic(self, key: str, onset: date, kind: str = "initial", force_visit: bool = True, extra: dict | None = None) -> bool:
        if key in self.cond:
            return False
        onset = max(onset, self.dob + timedelta(days=1))
        if onset < self.start:
            first = self.start + timedelta(days=self.rng.randint(0, 45))
            kind = "known_case" if kind == "initial" else kind
        else:
            first = onset
        if first >= self.end:
            if not force_visit:
                return False
            first = self.end - timedelta(days=1)
            if first < self.start:
                return False
        self.cond[key] = dict(onset=onset, first=first, resolved=None)
        d = DX[key]
        admit = self.rng.random() < d["admit"] * (0.6 if kind == "known_case" else 1)
        emergency = key in EMERGENCY_KEYS
        e = self.ev(first, key, kind, admit=admit, los=self.rng.randint(*d["los"]) if admit and d["los"][1] else (self.rng.randint(2, 5) if admit else 0),
                    icu=admit and self.rng.random() < d["icu"], emergency=emergency, **(extra or {}))
        if d["chronic"] and d["dept"] not in ("General Medicine", "Pediatrics") and kind == "initial" and self.rng.random() < 0.45:
            e["referral_from_gm"] = True
        self.after_new_condition(key, first, e)
        return True

    def after_new_condition(self, key: str, d: date, e: dict):
        """Surgical consequences and progression rules."""
        rng = self.rng
        if key in ELECTIVE_AFTER and not e.get("no_surgery"):
            skey, prob, (a, b) = ELECTIVE_AFTER[key]
            age_ok = not (skey == "tkr" and not (55 <= self.age(d + timedelta(days=b)) <= 85))
            if rng.random() < prob and age_ok:
                sd = d + timedelta(days=rng.randint(a, b))
                self.plan_elective(sd, key, skey)
                if skey == "cataract" and rng.random() < 0.45:
                    self.plan_elective(sd + timedelta(days=rng.randint(60, 240)), key, skey, second_eye=True)
            elif DX[key]["surgery"] and skey not in ("lobectomy", "prostatectomy", "radical_hysterectomy"):
                surg.CANDIDATES.append(dict(user_id=self.p["user_id"], key=skey, date=d, end=self.end))

    def plan_elective(self, d: date, key: str, skey: str, second_eye: bool = False):
        spec = SURGERIES[skey]
        if d >= self.end - timedelta(days=spec["los"][1] + 2) or d > config.REFERENCE_DATE:
            return
        for _ in range(14):
            s = pick_surgeon(spec["dept"], d, self.rng, emergency=False)
            if s:
                break
            d += timedelta(days=1)
        else:
            return
        if d >= self.end - timedelta(days=spec["los"][1] + 2):
            return
        los = self.rng.randint(*spec["los"])
        e = self.ev(d, key, "surgery", admit=True, los=los, surgery=skey, elective=True, surgeon=s["doctor_id"], second_eye=second_eye,
                    icu=self.rng.random() < spec["icu"])
        e["attach"] += [(-self.rng.randint(3, 14), "preop", key), (self.rng.randint(7, 14), "postop", key)]

    def plan_chronic(self):
        p, rng = self.p, self.rng
        prof = p["profile"]
        n = {"one_time": 0, "occasional": 1 if rng.random() < 0.15 else 0, "regular": 1 if rng.random() < 0.75 else 2,
             "chronic_multi": rng.randint(2, 4), "complex": rng.randint(2, 3)}[prof]
        pool = sorted(set(CHRONIC_POOL))
        for _ in range(n):
            for _try in range(25):
                pre = rng.random() < 0.25
                if pre:
                    onset = self.start - timedelta(days=rng.randint(180, 3650))
                else:
                    onset = self.rand_in(self.start, max(self.start, self.end - timedelta(days=30)))
                a = int(self.age(onset)) if onset > self.dob else 0
                ws = {k: self._chronic_weight(k, onset) for k in pool if k not in self.cond and eligible(k, a, p["gender"])}
                ws = {k: v for k, v in ws.items() if v > 0}
                if not ws:
                    continue
                key = weighted(rng, ws)
                self.add_chronic(key, onset)
                self.progress(key)
                break
        if prof == "complex" and not p["death_date"]:
            if p["rare"]:
                cands = [k for k in RARE_POOL if eligible(k, int(self.age(self.start)), p["gender"])]
                if cands:
                    k = rng.choice(cands)
                    self.add_chronic(k, self.start - timedelta(days=rng.randint(0, 2000)) if rng.random() < 0.6 else self.start)
            else:
                opts = ["ckd3", "copd", "hf_chain", "cancer", "cirrhosis_chain"]
                ch = rng.choice(opts)
                mid = self.rand_in(self.start, max(self.start, self.end - timedelta(days=200)))
                a = int(self.age(mid))
                if ch == "ckd3" and a >= 35:
                    self.add_chronic("ckd3", mid)
                    self.progress("ckd3")
                elif ch == "copd" and a >= 40:
                    self.add_chronic("copd", mid)
                    self.progress("copd")
                elif ch == "hf_chain" and a >= 40:
                    self.add_chronic("htn", mid - timedelta(days=rng.randint(700, 3000)))
                    self.add_chronic("cad", mid)
                    self.progress("cad")
                elif ch == "cancer":
                    cs = [k for k in CANCERS if eligible(k, a, self.p["gender"])]
                    if cs:
                        self.add_chronic(rng.choice(cs), mid)
                elif ch == "cirrhosis_chain" and a >= 30:
                    self.add_chronic("alcohol_dep", mid - timedelta(days=rng.randint(400, 3000)))
                    self.add_chronic("cirrhosis", mid)

    def progress(self, key: str):
        """Disease progression and complications over time."""
        rng, c = self.rng, self.cond.get(key)
        if not c:
            return
        on = c["first"]

        def later(lo_y, hi_y):
            return on + timedelta(days=int(rng.uniform(lo_y, hi_y) * 365))

        def maybe(prob, k, lo_y, hi_y, kind="complication"):
            d = later(lo_y, hi_y)
            if rng.random() < prob and d < self.end - timedelta(days=20) and eligible(k, int(self.age(d)), self.p["gender"]):
                if self.add_chronic(k, d, kind=kind, force_visit=False):
                    self.progress(k)
                    return True
            return False

        if key == "t2dm":
            maybe(0.4, "htn", 1, 8)
            maybe(0.4, "dyslipidemia", 0, 3)
            maybe(0.22, "t2dm_neuro", 5, 12)
            maybe(0.15, "t2dm_renal", 6, 14)
            maybe(0.15, "t2dm_eye", 5, 11)
            maybe(0.1, "cataract", 3, 10)
        elif key == "htn":
            maybe(0.15, "cad", 3, 10)
            maybe(0.06, "ckd3", 6, 14)
            if rng.random() < 0.04:
                d = later(4, 12)
                if self.start <= d < self.end - timedelta(days=10):
                    self.ev(d, "stroke", "acute", admit=True, los=rng.randint(*DX["stroke"]["los"]), icu=rng.random() < 0.4, emergency=True)
                    self.cond.setdefault("stroke", dict(onset=d, first=d, resolved=None))
        elif key == "cad":
            if rng.random() < 0.2:
                self.plan_elective(later(0.05, 0.4), "cad", "ptca")
            elif rng.random() < 0.06:
                d = later(0.1, 0.6)
                self.plan_cabg(d)
            if rng.random() < 0.18:
                d = later(1, 6)
                if self.start <= d < self.end - timedelta(days=15):
                    los = rng.randint(*DX["mi"]["los"])
                    s = rng.random() < DX["mi"]["surgery_p"]
                    self.ev(d, "mi", "acute", admit=True, los=los, icu=True, emergency=True, surgery="ptca" if s else None)
                    self.cond.setdefault("mi", dict(onset=d, first=d, resolved=d + timedelta(days=1)))
                    if rng.random() < 0.3:
                        d2 = d + timedelta(days=int(rng.uniform(1, 4) * 365))
                        if d2 < self.end - timedelta(days=20):
                            self.add_chronic("hf", d2, kind="complication", force_visit=False)
                            self.progress("hf")
        elif key == "hf":
            for _ in range(self._poisson(0.5 * self._years_left(on))):
                d = self.rand_in(on + timedelta(days=60), max(on + timedelta(days=61), self.end - timedelta(days=10)))
                if d < self.end - timedelta(days=10):
                    self.ev(d, "hf", "exacerbation", admit=True, los=rng.randint(*DX["hf"]["los"]), icu=rng.random() < 0.3, emergency=True)
        elif key == "ckd3":
            if maybe(0.4, "ckd4", 3, 6):
                pass
        elif key == "ckd4":
            c4 = self.cond["ckd4"]["first"]
            d5 = c4 + timedelta(days=int(rng.uniform(2, 4) * 365))
            if rng.random() < 0.5 and d5 < self.end - timedelta(days=30):
                if self.add_chronic("ckd5", d5, kind="complication", force_visit=False):
                    if rng.random() < 0.6:
                        self.plan_elective(d5 - timedelta(days=rng.randint(30, 75)), "ckd5", "av_fistula")
        elif key in ("asthma", "copd", "epilepsy", "t1dm", "sickle_cell"):
            rate = {"asthma": 0.35, "copd": 0.6, "epilepsy": 0.15, "t1dm": 0.08, "sickle_cell": 0.5}[key]
            ex_key = {"asthma": "asthma_exac", "copd": "copd_exac"}.get(key, key)
            for _ in range(self._poisson(rate * self._years_left(on))):
                d = self.rand_in(on + timedelta(days=30), max(on + timedelta(days=31), self.end - timedelta(days=5)))
                if d < self.end - timedelta(days=5):
                    dd = DX[ex_key]
                    admit = rng.random() < (dd["admit"] if ex_key != key else 0.5)
                    self.ev(d, ex_key, "exacerbation", admit=admit, los=rng.randint(*(dd["los"] if dd["los"][1] else (2, 4))) if admit else 0,
                            icu=admit and rng.random() < max(dd["icu"], 0.05), emergency=True)
        elif key == "obesity":
            maybe(0.2, "t2dm", 1, 8)
            maybe(0.12, "oa_knee", 2, 10)
            maybe(0.1, "sleep_apnea", 1, 6)
        elif key == "osteoporosis":
            d = later(2, 8)
            if rng.random() < 0.12 and self.start <= d < self.end - timedelta(days=15) and self.age(d) >= 60:
                los = rng.randint(*DX["fracture_hip"]["los"])
                self.ev(d, "fracture_hip", "acute", admit=True, los=los, emergency=True, surgery="hip_fix" if rng.random() < 0.9 else None)
        elif key == "alcohol_dep":
            maybe(0.2, "cirrhosis", 5, 15)
        elif key == "af":
            if rng.random() < 0.05:
                d = later(1, 6)
                if self.start <= d < self.end - timedelta(days=15):
                    self.ev(d, "stroke", "acute", admit=True, los=rng.randint(*DX["stroke"]["los"]), icu=True, emergency=True)
        elif key == "hyperthyroid":
            c["resolved"] = c["first"] + timedelta(days=rng.randint(540, 720))
        elif key == "tb":
            c["resolved"] = c["first"] + timedelta(days=182)
        elif key in CANCERS:
            c["remission"] = c["first"] + timedelta(days=rng.randint(300, 540))

    def plan_cabg(self, d: date):
        self.plan_elective(d, "cad", "cabg")

    def _years_left(self, d: date) -> float:
        return max(0.0, (self.end - d).days / 365.25)

    def _poisson(self, lam: float) -> int:
        lam = min(lam, 30)
        L, k, pr = math.exp(-lam), 0, 1.0
        while True:
            pr *= self.rng.random()
            if pr <= L:
                return k
            k += 1

    def plan_death_chain(self):
        p, rng = self.p, self.rng
        D = p["death_date"]
        cause = p["death_cause"]
        age_d = p["age_at_death"]
        in_hosp = p["death_in_hospital"]
        final = None

        def pre(key, lo_y, hi_y):
            on = D - timedelta(days=int(rng.uniform(lo_y, hi_y) * 365))
            if eligible(key, int(self.age(max(on, self.dob))), p["gender"]):
                self.add_chronic(key, on)

        if cause == "cardiovascular":
            if age_d >= 30:
                pre("htn", 5, 15)
                if rng.random() < 0.5 and age_d >= 35:
                    pre("t2dm", 4, 14)
                pre("cad", 1, 6)
            if rng.random() < 0.5 or age_d < 40:
                final = "mi"
            else:
                pre("hf", 1, 3)
                final = "hf"
        elif cause == "cancer":
            cs = [k for k in CANCERS if eligible(k, age_d, p["gender"])] or ["all"]
            k = rng.choice(cs)
            on = D - timedelta(days=int(rng.uniform(0.4, 4) * 365))
            self.add_chronic(k, max(on, self.dob + timedelta(days=200)))
            final = k
        elif cause == "stroke":
            pre("htn", 3, 15)
            if rng.random() < 0.4 and age_d >= 35:
                pre("t2dm", 3, 12)
            if rng.random() < 0.25:
                pre("af", 1, 5)
            final = "stroke"
        elif cause == "respiratory":
            if (p["smoking"] != "Never" or age_d > 60) and age_d >= 40:
                pre("copd", 3, 12)
                final = "copd_exac"
            else:
                final = "pneumonia"
        elif cause == "kidney":
            if age_d >= 30:
                pre("t2dm" if rng.random() < 0.6 else "htn", 8, 18)
            pre("ckd3", 5, 10)
            pre("ckd4", 2, 4.5)
            pre("ckd5", 0.3, 1.8)
            final = "ckd5"
        elif cause == "infection":
            opts = {"sepsis": 0.5, "dengue": 0.1, "malaria_falc": 0.1}
            if date(2020, 4, 1) <= D <= date(2022, 2, 28):
                opts["covid"] = 0.6
            final = weighted(rng, opts)
        elif cause == "accident":
            final = "polytrauma"
        elif cause == "neuro_degenerative":
            pre(rng.choice(["alzheimers", "parkinsons"]) if age_d >= 62 else "parkinsons", 3, 9)
            final = "pneumonia"
        elif cause == "liver":
            pre("alcohol_dep", 8, 20)
            pre("cirrhosis", 1, 5)
            final = "cirrhosis"
        self.final_key = final or "sepsis"
        for k in list(self.cond):
            if not k.startswith("_"):
                self.progress_limited(k)
        if in_hosp or cause in ("cancer", "kidney"):
            los = rng.randint(1, 4) if final in ("mi", "polytrauma") else rng.randint(2, 12)
            start = max(self.start, D - timedelta(days=los))
            self.death_event = dict(date=start, key=self.final_key, kind="death", admit=True, los=(D - start).days, icu=rng.random() < 0.75,
                                    surgery="ex_lap" if final == "polytrauma" and rng.random() < 0.35 else None, elective=False, emergency=True,
                                    fatal=True, attach=[], vaccines=[], link=None)
            p["death_place"] = "In-hospital (ICU)" if self.death_event["icu"] else "In-hospital (ward)"
        else:
            if rng.random() < 0.25 and D >= self.start:
                self.death_event = dict(date=D, key=self.final_key, kind="brought_dead", admit=False, los=0, icu=False, surgery=None,
                                        elective=False, emergency=True, fatal=True, attach=[], vaccines=[], link=None)
                p["death_place"] = "Brought dead to Emergency Department"
            else:
                p["death_place"] = rng.choice(["Home", "Home", "Other healthcare facility", "Other healthcare facility", "Place of accident"]
                                              if final == "polytrauma" else ["Home", "Home", "Other healthcare facility"])

    def progress_limited(self, key):
        if key in ("asthma", "copd", "epilepsy", "hf"):
            self.progress(key)

    def plan_acute(self):
        p, rng = self.p, self.rng
        prof = p["profile"]
        clinical = sum(1 for e in self.events if e["kind"] not in ("well_child", "vax"))
        if self.death_event:
            clinical += 1
        years = max(0.05, (self.end - self.start).days / 365.25)
        a0 = self.age(self.start)
        rate = 0.6 if a0 < 12 else (0.25 if a0 < 60 else 0.35)
        if prof == "one_time":
            n = 0 if clinical >= 1 else 1
        elif prof == "occasional":
            n = max(0, rng.randint(2, 5) - clinical)
        else:
            n = min(self._poisson(rate * years), 12)
        n_check = 0
        for i in range(n):
            d = self.rand_in(self.start, max(self.start, self.end - timedelta(days=1)))
            adult = self.age(d) >= 18
            if adult and rng.random() < (0.3 if prof in ("one_time", "occasional") else 0.12) and \
                    all(abs((d - x["date"]).days) > 330 for x in self.events if x["kind"] == "checkup"):
                self.ev(d, "checkup", "checkup")
                n_check += 1
                continue
            key = self.pick_acute(d)
            if not key:
                self.ev(d, "checkup" if adult else "well_child", "checkup")
                continue
            dd = DX[key]
            admit = rng.random() < dd["admit"]
            surg_key = EMERGENCY_SURGERY.get(key)
            do_surg = surg_key and rng.random() < dd["surgery_p"]
            emergency = key in EMERGENCY_KEYS or (admit and rng.random() < 0.6)
            if do_surg:
                admit = True
            los = rng.randint(*dd["los"]) if admit and dd["los"][1] else (rng.randint(1, 3) if admit else 0)
            if do_surg:
                los = max(los, SURGERIES[surg_key]["los"][0])
            e = self.ev(d, key, "acute", admit=admit, los=los, icu=admit and rng.random() < dd["icu"], emergency=emergency,
                        surgery=surg_key if do_surg else None)
            if admit or dd["severity"] in ("Severe", "Critical") or rng.random() < 0.2:
                e["attach"].append((rng.randint(7, 21), "review", key))
            if key == "fracture_radius" and not do_surg:
                e["attach"].append((rng.randint(38, 46), "review", key))
            if key in ELECTIVE_AFTER:
                self.after_new_condition(key, d, e)
            if key in ("gallstones",) and rng.random() < 0.15:
                d2 = d + timedelta(days=rng.randint(20, 200))
                if d2 < self.end - timedelta(days=10):
                    self.ev(d2, "cholecystitis", "acute", admit=True, los=rng.randint(3, 6), emergency=True,
                            surgery="lap_chole" if rng.random() < 0.85 else None)

    def pick_acute(self, d: date) -> str | None:
        p = self.p
        a = int(self.age(d))
        ws = {}
        for k in ACUTE_POOL:
            dd = DX[k]
            if not eligible(k, a, p["gender"]):
                continue
            if dd["season"] and not (dd["season"][0] <= d.month <= dd["season"][1]):
                continue
            if dd["window"] and not (date.fromisoformat(dd["window"][0]) <= d <= date.fromisoformat(dd["window"][1])):
                continue
            if k in ("delivery_normal", "delivery_cs", "pregnancy", "gdm", "preeclampsia", "newborn", "neonatal_jaundice", "well_child", "checkup"):
                continue
            w = dd["weight"]
            occ = p["occupation_kind"]
            if occ == "farm" and k in ("snakebite", "dog_bite", "open_wound"):
                w *= 8
            if occ == "driver" and k in ("fracture_tibia", "concussion", "back_pain"):
                w *= 3
            if occ == "manual" and k in ("open_wound", "back_pain", "fracture_radius", "burn"):
                w *= 2.5
            if occ == "desk" and k in ("back_pain",):
                w *= 1.5
            if k == "covid":
                w *= 3
            if a < 12 and k in ("urti", "viral_fever", "gastroenteritis", "otitis_media", "tonsillitis"):
                w *= 2
            ws[k] = w
        return weighted(self.rng, ws) if ws else None

    def plan_vaccines_adult(self):
        p, rng = self.p, self.rng
        if p["death_date"] and p["death_date"] < date(2021, 4, 1):
            return
        if p["profile"] != "one_time" and self.age(date(2021, 5, 1)) >= 18 and self.start <= date(2022, 6, 30) and self.end > date(2021, 3, 1) and rng.random() < 0.45:
            a = self.age(date(2021, 3, 1))
            lo, hi = (date(2021, 3, 1), date(2021, 4, 30)) if a >= 60 else ((date(2021, 4, 1), date(2021, 6, 30)) if a >= 45 else (date(2021, 5, 1), date(2021, 9, 30)))
            d1 = self.rand_in(max(lo, self.start), max(max(lo, self.start), hi))
            if d1 < self.end and d1 >= self.start:
                self.ev(d1, "vax_covid", "vax", vaccines=[("COVID-19 vaccine", "Dose 1")])
                d2 = d1 + timedelta(days=rng.randint(84, 98))
                if d2 < self.end:
                    self.ev(d2, "vax_covid", "vax", vaccines=[("COVID-19 vaccine", "Dose 2")])
                    if rng.random() < (0.3 if a >= 60 else 0.15):
                        d3 = max(d2 + timedelta(days=270), date(2022, 1, 10)) + timedelta(days=rng.randint(0, 120))
                        if d3 < self.end:
                            self.ev(d3, "vax_covid", "vax", vaccines=[("COVID-19 vaccine", "Precaution (booster) dose")])
        for yr in range(2015, 2026):
            d = date(yr, 10, 1) + timedelta(days=rng.randint(0, 55))
            if self.start <= d < self.end and self.age(d) >= 60 and rng.random() < 0.12:
                self.ev(d, "vax_influenza", "vax", vaccines=[("Influenza (inactivated)", f"Annual dose {yr}-{yr + 1}")])

    def plan_followups(self):
        rng = self.rng
        clinical = sum(1 for e in self.events if e["kind"] not in ("well_child", "vax")) + (1 if self.death_event else 0)
        need = self.target - clinical
        pool, mandatory = [], []
        limit_end = self.death_event["date"] if (self.death_event and self.death_event["kind"] == "death") else self.end
        for k, c in self.cond.items():
            if k.startswith("_") or not DX[k]["chronic"]:
                continue
            lo_m, hi_m = DX[k]["followup_months"]
            stop = min(limit_end, c["resolved"] or limit_end)
            d = c["first"]
            if k == "tb":
                for m in range(1, 7):
                    fd = c["first"] + timedelta(days=30 * m + rng.randint(-3, 3))
                    if fd < limit_end:
                        mandatory.append((fd, k, "resolution" if m == 6 else "followup"))
                continue
            if k == "hyperthyroid":
                rd = c["resolved"]
                if rd and rd < limit_end:
                    mandatory.append((rd, k, "resolution"))
                    stop = rd - timedelta(days=20)
            while True:
                d = d + timedelta(days=int(rng.uniform(lo_m, hi_m) * 30.4))
                if d >= stop - timedelta(days=1):
                    break
                pool.append((d, k, "followup"))
        for fd, k, kind in mandatory:
            self.ev(fd, k, kind)
        need -= len(mandatory)
        if need > 0 and pool:
            pick = pool if len(pool) <= need else rng.sample(pool, need)
            for fd, k, kind in pick:
                self.ev(fd, k, kind)
            need -= len(pick)
        # spare visit budget: minor acute illnesses and at most one routine check-up per year
        tries = 0
        checkups = [e["date"] for e in self.events if e["kind"] == "checkup"]
        while need > 0 and tries < 80:
            tries += 1
            d = self.rand_in(self.start, max(self.start, limit_end - timedelta(days=1)))
            if self.age(d) >= 18 and rng.random() < 0.35:
                if all(abs((d - c).days) > 330 for c in checkups):
                    self.ev(d, "checkup", "checkup")
                    checkups.append(d)
                    need -= 1
                continue
            k = self.pick_acute(d)
            if k and DX[k]["admit"] < 0.3 and k not in EMERGENCY_SURGERY and k not in ELECTIVE_AFTER:
                self.ev(d, k, "acute")
                need -= 1

    # ---------------------------------------------------------------- scheduling
    def dept_for(self, key: str, d: date, kind: str) -> str:
        dept = DX[key]["dept"]
        if self.age(d) < 14 and dept in PEDIATRIC_DEPTS:
            return "Pediatrics"
        if kind in ("antenatal", "postnatal", "delivery"):
            return "Obstetrics & Gynecology"
        if kind == "referral_src":
            return "Pediatrics" if self.age(d) < 14 else "General Medicine"
        return dept

    def finalize(self):
        rng = self.rng
        limit = self.end
        if self.death_event and self.death_event["kind"] == "death":
            limit = self.death_event["date"]
        if self.death_event and self.death_event["kind"] == "brought_dead":
            limit = self.death_event["date"]
        heap = []
        for i, e in enumerate(self.events):
            if self.start <= e["date"] < limit and e["date"] <= config.REFERENCE_DATE:
                heapq.heappush(heap, (e["date"], 0 if e["admit"] else 1, i, e))
        out, busy_until, last_day, seq = [], None, None, len(self.events)
        death_bound = self.p["death_date"] is not None
        while heap:
            d, _, _, e = heapq.heappop(heap)
            moved = False
            if busy_until and d <= busy_until:
                d = d + timedelta(days=7 * math.ceil(((busy_until - d).days + 1) / 7)) if e["elective"] else busy_until + timedelta(days=rng.randint(2, 12))
                moved = True
            elif last_day and d == last_day and not e["admit"]:
                d = d + timedelta(days=rng.randint(1, 5))
                moved = True
            dept = self.dept_for(e["key"], d, e["kind"])
            if not e["emergency"] and e["kind"] in OPD_KINDS:
                shift = 0
                while not opd_ok(dept, d) and shift < 7:
                    d += timedelta(days=1)
                    shift += 1
                    moved = True
            if d >= limit or d > config.REFERENCE_DATE:
                continue
            if e["admit"] and death_bound and d + timedelta(days=e["los"]) >= limit:
                continue
            if e["elective"] and e.get("surgeon"):
                s_ = next((x for x in DOCTORS if x["doctor_id"] == e["surgeon"]), None)
                if not (s_ and employed(s_, d) and wd(d) in s_["operation_days"].split(", ")):
                    s2 = pick_surgeon(SURGERIES[e["surgery"]]["dept"], d, rng, emergency=False)
                    if not s2:
                        continue
                    e["surgeon"] = s2["doctor_id"]
            if moved:
                e["_moved"] = e.get("_moved", 0) + 1
                if e["_moved"] > 6:
                    continue
                e["date"] = d
                seq += 1
                heapq.heappush(heap, (d, 0 if e["admit"] else 1, seq, e))
                continue
            if e["admit"] and d + timedelta(days=e["los"]) > config.REFERENCE_DATE:
                e["los"] = max(0, (config.REFERENCE_DATE - d).days)   # still admitted at the reference date
                e["still_admitted"] = True
            e["department"] = dept
            out.append(e)
            if e["admit"]:
                busy_until = d + timedelta(days=e["los"])
                last_day = busy_until
            else:
                last_day = d
        # attached pre-op / post-op / review / post-natal visits
        intervals = [(e["date"], e["date"] + timedelta(days=e["los"])) for e in out if e["admit"]]
        days = {e["date"] for e in out}
        extra = []
        for e in out:
            for off, kind, key in e["attach"]:
                base = e["date"] if off < 0 else e["date"] + timedelta(days=e["los"])
                d = base + timedelta(days=off)
                dept = self.dept_for(key, d, kind)
                tries = 0
                while not opd_ok(dept, d) and tries < 7:
                    d += timedelta(days=1 if off > 0 else -1)
                    tries += 1
                if d < self.start or d >= limit or d > config.REFERENCE_DATE or d in days or any(a <= d <= b for a, b in intervals):
                    continue
                days.add(d)
                extra.append(dict(date=d, key=key, kind=kind, admit=False, los=0, icu=False, surgery=None, elective=False, emergency=False,
                                  fatal=False, attach=[], vaccines=[], link=None, department=dept, parent=e))
        out += extra
        if self.death_event:
            de = self.death_event
            de["department"] = "Emergency Medicine" if de["kind"] == "brought_dead" else self.dept_for(de["key"], de["date"], "death")
            out = [e for e in out if (e["date"] + timedelta(days=e["los"]) if e["admit"] else e["date"]) < de["date"]]
            out.append(de)
        out.sort(key=lambda e: (e["date"], 0 if e["kind"] in ("newborn",) else 1))
        if not out:  # every registered patient has at least one encounter
            d = self.start
            k = "checkup" if self.age(d) >= 18 else (self.pick_acute(d) or "well_child")
            dept = self.dept_for(k, d, "checkup")
            out = [dict(date=d, key=k, kind="checkup" if k in ("checkup", "well_child") else "acute", admit=False, los=0, icu=False, surgery=None,
                        elective=False, emergency=True, fatal=False, attach=[], vaccines=[], link=None, department=dept)]
        self.final = out

    # ---------------------------------------------------------------- state for labs / vitals / meds
    def egfr(self, d: date) -> float:
        a = self.age(d)
        base = (105 - 0.85 * max(0.0, a - 30)) + self.egfr_base
        if a < 12:
            base = 110
        c3, c4, c5 = self.cond.get("ckd3"), self.cond.get("ckd4"), self.cond.get("ckd5")
        if c5 and d >= c5["onset"]:
            return max(5, 13 - 2.5 * (d - c5["onset"]).days / 365.25 + self.rng.uniform(-1.5, 1.5))
        if c4 and d >= c4["onset"]:
            yrs = (d - c4["onset"]).days / 365.25
            return max(15.5, 29 - 4 * yrs + self.rng.uniform(-1.5, 1.5))
        if c3 and d >= c3["onset"]:
            yrs = (d - c3["onset"]).days / 365.25
            return max(31, 56 - 4.5 * yrs + self.rng.uniform(-2, 2))
        r = self.cond.get("t2dm_renal")
        if r and d >= r["onset"]:
            return max(45, 72 - 1.5 * (d - r["onset"]).days / 365.25 + self.rng.uniform(-3, 3))
        return max(60, base + self.rng.uniform(-4, 4))

    def hba1c(self, d: date, e: dict) -> float | None:
        for k in ("t2dm",):
            c = self.cond.get(k)
            if c and d >= c["onset"]:
                if e["kind"] in ("initial",) and e["key"] == "t2dm":
                    self.a1c["last"] = d
                    return round(self.a1c["peak"], 1)
                last = self.a1c["last"] or c["first"]
                v = self.a1c["base"] + self.a1c["drift"] * max(0, (d - last).days) / 365.25 + self.rng.uniform(-0.3, 0.3)
                if e["kind"] == "known_case":
                    v += self.rng.uniform(0.2, 1.2)
                return round(min(v, 12.8), 1)
            if c and 0 < (c["onset"] - d).days < 3 * 365:
                return round(self.rng.uniform(5.8, 6.4), 1)
        c1 = self.cond.get("t1dm")
        if c1 and d >= c1["onset"]:
            return round(self.rng.uniform(7.2, 9.4), 1)
        if e["key"] == "gdm":
            return round(self.rng.uniform(5.6, 6.2), 1)
        return None

    def pregnant_on(self, d: date) -> bool:
        return any(C <= d <= D for C, D in self.pregnancies)

    def state(self, e: dict, mm) -> dict:
        d, key, rng = e["date"], e["key"], self.rng
        p = self.p
        st = dict(sex=p["gender"], age=self.age(d))
        st["pregnant"] = self.pregnant_on(d) and e["kind"] not in ("delivery", "postnatal")
        st["asthma"] = self.active("asthma", d)
        st["vascular"] = self.active_any(("cad", "stroke", "tia"), d) or "mi" in self.cond and self.cond["mi"]["onset"] <= d
        st["recent_mi"] = "mi" in self.cond and 0 <= (d - self.cond["mi"]["onset"]).days <= 365
        st["diabetic"] = self.active_any(("t2dm", "t1dm"), d)
        st["ckd"] = self.active_any(("ckd3", "ckd4", "ckd5", "t2dm_renal"), d)
        st["egfr"] = self.egfr(d)
        if key == "aki" or (key in ("sepsis",) and rng.random() < 0.5):
            st["egfr"] = rng.uniform(18, 38)
        st["hba1c"] = self.hba1c(d, e)
        st["hba1c_high"] = bool(st["hba1c"] and st["hba1c"] >= 8.0 and key.startswith("t2dm") and e["kind"] == "followup")
        if key == "hypothyroid":
            st["thyroid"] = "hypo_untreated" if e["kind"] in ("initial",) else "hypo_treated"
            st["tsh_off"] = e["kind"] == "followup" and rng.random() < 0.2
        elif key == "hyperthyroid":
            st["thyroid"] = "hyper_untreated" if e["kind"] == "initial" else "hyper_treated"
        elif self.active("hypothyroid", d):
            st["thyroid"] = "hypo_treated"
        on_statin = mm.has_class("statin")
        ldl = self.ldl_base
        if self.active("dyslipidemia", d) or self.active("cad", d):
            ldl = self.rng.uniform(165, 215) if not on_statin else self.ldl_base * rng.uniform(0.5, 0.75)
        st["ldl"] = ldl
        st["metabolic"] = self.active_any(("obesity", "t2dm", "dyslipidemia", "fatty_liver"), d)
        inf = INFECTION.get(key)
        if inf and e["kind"] in ("acute", "exacerbation", "death", "initial", "known_case"):
            st["infection"] = inf
        if key == "uti" and e["admit"]:
            st["infection"] = "uti_severe"
        if key == "tb" and e["kind"] in ("followup", "resolution"):
            st["infection"], st["tb_treated"] = "tb", (d - self.cond["tb"]["first"]).days > 50
        st["liver"] = {"hep_a": "hepatitis", "hep_b": "chronic_hbv", "fatty_liver": "fatty", "cirrhosis": "cirrhosis",
                       "cholecystitis": "obstructive", "malaria_falc": "mild", "dengue": "mild", "typhoid": "mild"}.get(key)
        if self.active("hep_b", d) and not st["liver"]:
            st["liver"] = "chronic_hbv"
        if self.active("cirrhosis", d):
            st["liver"] = "cirrhosis"
        st["mi"] = key == "mi" or (key == "cad" and e.get("fatal"))
        st["hf"] = self.active("hf", d) or key == "hf"
        st["appendicitis"] = key == "appendicitis"
        st["pancreatitis"] = key == "pancreatitis"
        st["leukemia"] = key in ("all", "aml") and e["kind"] in ("initial", "known_case", "death", "followup") and not (
            self.cond.get(key, {}).get("remission") and d > self.cond[key]["remission"])
        st["thal"] = self.active("thalassemia", d)
        st["sle"], st["wilson"], st["hemophilia"] = key == "sle", key == "wilson", self.active("hemophilia_a", d)
        st["ra"] = self.active("ra", d)
        st["inflammatory"] = key in ("ra", "sle") or (inf == "bacterial")
        st["bph"], st["prostate_ca"], st["colon_ca"] = self.active("bph", d), self.active("ca_prostate", d), self.active("ca_colon", d)
        st["gdm"] = key == "gdm"
        st["preeclampsia"] = key == "preeclampsia"
        st["neo_jaundice"] = key == "neonatal_jaundice"
        st["malnourished"] = key == "malnutrition"
        st["snake"] = key == "snakebite"
        st["dehydrated"] = key in ("gastroenteritis", "rotavirus", "dengue")
        st["iron_low"] = key in ("iron_def_anemia",) or (key == "fibroid" and rng.random() < 0.5)
        st["b12_low"] = key == "b12_def" or (key == "t2dm_neuro" and rng.random() < 0.3)
        st["vitd_low"] = key in ("vitd_def", "osteoporosis") or rng.random() < 0.12
        st["diabetic_renal"] = self.active("t2dm_renal", d)
        hb = None
        female = p["gender"] == "Female"
        if st["iron_low"]:
            hb = rng.uniform(7.4, 10.2) if female else rng.uniform(8.8, 11.5)
        elif self.active_any(("ckd4", "ckd5"), d):
            hb = rng.uniform(8.2, 10.4)
        elif st["thal"]:
            hb = rng.uniform(6.8, 8.9)
        elif any(self.active(k, d) for k in CANCERS) and e["kind"] in ("followup", "death"):
            hb = rng.uniform(8.8, 11.2)
        elif st["b12_low"] and key == "b12_def":
            hb = rng.uniform(8.5, 11)
        st["hb"] = hb
        st["anemic"] = hb is not None and hb < 11
        if key == "dengue":
            st["platelets"] = rng.uniform(22, 95) if e["admit"] else rng.uniform(85, 140)
        htn = self.active("htn", d)
        st["bp_high"] = htn and ((e["kind"] in ("initial",) and key == "htn") or (e["kind"] == "followup" and key == "htn" and rng.random() < 0.22))
        return st

    def vitals(self, e: dict, st: dict) -> dict:
        rng, p, key, d = self.rng, self.p, e["key"], e["date"]
        a = st["age"]
        if a < 1:
            months = max(0, (d - self.dob).days / 30.4)
            w, h = 3.2 + 0.55 * min(months, 12), 50 + 2.1 * min(months, 12)
            hr, rr, sbp, dbp = rng.randint(110, 155), rng.randint(30, 48), rng.randint(70, 90), rng.randint(40, 55)
        elif a < 13:
            w, h = 2 * a + 8, 6 * a + 77
            hr, rr, sbp, dbp = rng.randint(80, 118), rng.randint(18, 28), rng.randint(90, 110), rng.randint(55, 72)
        else:
            adult_w = p["bmi_base"] * (p["height_cm"] / 100) ** 2
            if a < 18:
                f = (a - 12) / 6
                w, h = 32 + f * (adult_w - 32), 149 + f * (p["height_cm"] - 149)
            else:
                drift = (a - 30) * 0.12 if a < 60 else 3.6 - (a - 60) * 0.15
                w, h = adult_w + drift, p["height_cm"] - (0.08 * (a - 60) if a > 60 else 0)
                if self.active("obesity", d):
                    w = max(w, 31 * (h / 100) ** 2)
                if any(self.active(k, d) for k in CANCERS) or key in ("tb",):
                    w *= 0.9
            hr, rr = rng.randint(66, 92), rng.randint(14, 18)
            sbp = int(rng.gauss(112 + max(0, a - 30) * 0.45, 8))
            dbp = int(rng.gauss(72 + max(0, a - 30) * 0.15, 6))
            if self.active("htn", d):
                sbp, dbp = (rng.randint(150, 178), rng.randint(94, 108)) if st["bp_high"] else (rng.randint(124, 142), rng.randint(78, 89))
        w *= rng.uniform(0.97, 1.03)
        if key == "malnutrition":
            w *= 0.8
        temp = round(rng.uniform(36.4, 37.2), 1)
        spo2 = rng.randint(96, 100)
        if key in FEVER and e["kind"] in ("acute", "exacerbation", "death", "initial", "brought_dead") and key not in ("tb",):
            temp = round(rng.uniform(38.0, 39.9), 1)
            hr += rng.randint(8, 20)
        if key in RESP_DISTRESS and e["kind"] in ("acute", "exacerbation", "death", "initial", "known_case"):
            lo, hi = RESP_DISTRESS[key]
            spo2, rr = rng.randint(lo, hi), rr + rng.randint(6, 12)
        if key in ("sepsis", "polytrauma") or (e.get("fatal") and key in ("mi", "hf")):
            sbp, dbp, hr = rng.randint(78, 96), rng.randint(44, 60), rng.randint(112, 138)
        if key == "preeclampsia":
            sbp, dbp = rng.randint(150, 168), rng.randint(98, 112)
        if key == "mi":
            hr = rng.randint(92, 118)
        h = round(h, 1)
        w = round(w, 1)
        bmi = round(w / (h / 100) ** 2, 1)
        return dict(sbp=sbp, dbp=dbp, hr=hr, temp=temp, rr=rr, spo2=spo2, weight=w, height=h, bmi=bmi,
                    pain=rng.randint(4, 8) if key in ("appendicitis", "kidney_stone", "fracture_hip", "fracture_tibia", "fracture_radius", "mi", "cholecystitis", "pancreatitis") else rng.randint(0, 3))

    # ---------------------------------------------------------------- encounter building
    def build(self):
        p, rng = self.p, self.rng
        mm = meds.MedManager(p)
        first_rx = len(meds.ROWS)
        prev_dx: list[tuple[str, int]] = []
        seen_keys: set[str] = set()
        encs = []
        link_src = {}
        last_doc_visit: dict[str, date] = {}
        total = len(self.final)
        for idx, e in enumerate(self.final):
            d, key, kind = e["date"], e["key"], e["kind"]
            dxi = DX[key]
            age = self.age(d)
            dept = e["department"]
            ed_only = (e["emergency"] and not e["admit"]) or kind == "brought_dead"
            if ed_only:
                dept = "Emergency Medicine"
            if e.get("surgeon") and kind == "surgery":
                doc = next(x for x in DOCTORS if x["doctor_id"] == e["surgeon"])
            else:
                doc = pick_doctor(dept, d, rng, opd=kind in OPD_KINDS and not e["emergency"], prefer=self.prefs.get(dept))
            if dept not in ("Emergency Medicine",):
                self.prefs[dept] = doc["doctor_id"]
            surgeon = None
            if e["surgery"] and kind != "surgery":
                sdept = SURGERIES[e["surgery"]]["dept"]
                surgeon = pick_surgeon(sdept, d, rng, emergency=True)
                if surgeon is None:
                    e["surgery"] = None
                elif e["admit"]:
                    doc = surgeon if sdept == dept or dept in ("Emergency Medicine",) else doc
            enc = dict(encounter_id=_enc_ids.next(), user_id=p["user_id"], date=d, department=dept, doctor_id=doc["doctor_id"], key=key, kind=kind)
            if e["admit"]:
                enc["discharge_date"] = d + timedelta(days=e["los"])
            visit_type = self.visit_type(e, d)
            st = self.state(e, mm)
            v = None if visit_type == "Teleconsultation" else self.vitals(e, st)
            if v:
                addl.add_vitals(enc, v, "Emergency triage" if e["emergency"] else ("Admission" if e["admit"] else "OPD triage"),
                                datetime(d.year, d.month, d.day, rng.randint(8, 19), rng.choice([0, 15, 30, 45])), rng)
            # ---- labs
            lab_codes = self.labs_for(e, st)
            lab_results = {}
            for code in lab_codes:
                lab_results[code] = labs.order(enc, code, st, rng)
            # ---- condition status and treatment
            status = self.condition_status(e, st, lab_results)
            notes_tx = []
            if kind in ("initial", "known_case", "complication") and dxi["chronic"]:
                started = meds.chronic_start(mm, key, enc, st, rng)
                if started:
                    notes_tx.append("Started " + ", ".join(DRUGS[k]["name"] for k in started))
            elif kind == "followup" and dxi["chronic"]:
                ch = meds.chronic_adjust(mm, key, enc, st, rng)
                if ch:
                    notes_tx.append(ch)
                    if st.get("intensified"):
                        self.a1c["last"] = d
                        self.a1c["base"] = max(6.3, self.a1c["base"] - 0.15)
                else:
                    notes_tx.append("Continue current medications")
            elif kind == "resolution":
                if key == "hyperthyroid":
                    mm.stop("carbimazole", d, "Completed", "Course completed - patient euthyroid")
                    self.cond[key]["resolved"] = d
                notes_tx.append("Treatment completed; condition resolved")
            elif kind in ("acute", "exacerbation", "delivery", "death", "initial", "known_case", "complication"):
                started = mm.course(key, enc, st)
                if key == "mi":
                    started += meds.chronic_start(mm, "mi", enc, st, rng)
                if started:
                    notes_tx.append("Prescribed " + ", ".join(DRUGS[k]["name"] for k in started))
            if kind == "antenatal" and e.get("antenatal_first"):
                for cls in ("acei", "arb", "statin"):
                    mm.stop_class(cls, d, "Discontinued", "Stopped - contraindicated in pregnancy")
                mm.course("pregnancy", enc, st)
                if self.active("htn", d):
                    mm.start("nifedipine", enc, "htn", st)
                notes_tx.append("Antenatal supplements started")
            if kind == "postnatal" and self.active("htn", d) and not mm.has_class("arb"):
                mm.stop_class("ccb", d, "Changed", "Switched back to pre-pregnancy antihypertensive after delivery")
                mm.start("telmisartan", enc, "htn", st)
            if kind == "preop":
                notes_tx.append("Pre-anaesthetic check-up done; fit for surgery")
            # ---- imaging & procedures
            img_notes = []
            for code in self.imaging_for(e):
                study, imp = addl.add_imaging(enc, code, key, f"{dxi['name']} - {kind}", rng)
                img_notes.append(f"{study}: {imp}")
            proc_names = []
            for code, note in self.procedures_for(e, st):
                proc_names.append(addl.add_procedure(enc, code, dxi["name"], rng, notes=note))
            if kind == "preop" and age >= 40:
                proc_names.append(addl.add_procedure(enc, "ECG", "Pre-operative assessment", rng))
            # ---- vaccines
            vac_given = []
            for vname, dose in e["vaccines"]:
                addl.add_vaccination(p, enc, vname, dose, d, rng)
                vac_given.append(f"{vname} ({dose})")
            if kind == "antenatal" and e.get("ga_weeks", 0) in range(14, 30) and rng.random() < 0.9:
                addl.add_vaccination(p, enc, "Tetanus toxoid (TT)", "Dose (pregnancy)", d, rng)
                vac_given.append("Td/TT (pregnancy)")
            if key in ("open_wound", "burn") or (key == "dog_bite"):
                addl.add_vaccination(p, enc, "Anti-rabies vaccine" if key == "dog_bite" else "Tetanus toxoid (TT)", "Day 0" if key == "dog_bite" else "Booster", d, rng)
            # ---- admission & surgery
            admission_id = ""
            surgery_rec = None
            if e["admit"]:
                admission_id = adm.new_admission_id()
                if e["surgery"]:
                    surgery_rec = self.record_surgery(e, enc, admission_id, surgeon or doc, st)
                    proc_names.append(surgery_rec["name"])
                    for drug, days in (("cefazolin", 1), ("paracetamol", 7)) + ((("tramadol", 3),) if surgery_rec["key"] not in ("cataract",) else ()):
                        mm.start(drug, enc, key, st, days=days)
                    if surgery_rec["key"] == "cataract":
                        mm.start("moxifloxacin_eye", enc, key, st, days=14)
                # repeat investigations on discharge day
                if e["los"] >= 2 and lab_codes:
                    st2 = dict(st)
                    if key == "dengue":
                        st2["platelets"] = rng.uniform(105, 175)
                    if st.get("infection"):
                        st2["infection"] = None if not e.get("fatal") else st["infection"]
                    if key == "aki":
                        st2["egfr"] = rng.uniform(55, 85)
                    for code in [c for c in lab_codes if c in ("CBC", "KFT", "ELEC", "CRP", "LFT")][:3]:
                        labs.order(enc, code, st2, rng, test_date=enc["discharge_date"])
                    # daily inpatient vitals
                    for day in range(1, min(e["los"], 8) + 1):
                        vv = self.vitals(dict(e, kind="followup" if day > 1 and not e.get("fatal") else e["kind"]), st)
                        addl.add_vitals(enc, vv, f"Inpatient day {day + 1}", datetime(d.year, d.month, d.day, 8, 0) + timedelta(days=day), rng)
            # ---- text fields
            comp_orig, comp_en, lang = self.complaint(e, age)
            symptoms = "; ".join(s.strip() for s in dxi["symptoms"].split(";")[: rng.randint(2, 4)]) if dxi["symptoms"] != "Not applicable" else "None"
            pre_existing = [DX[k]["name"] for k, c in self.cond.items() if not k.startswith("_") and DX[k]["chronic"] and c["first"] < d
                            and (c["resolved"] is None or c["resolved"] > d) and k != key]
            prev = "; ".join(f"{n} ({y})" for n, y in prev_dx[-6:]) or "No significant past medical history"
            onset = self.onset_for(e)
            severity = self.severity(e, st)
            disposition, enc_status = self.disposition(e)
            nxt = self.next_same(idx, key)
            fu_req, fu_date = self.followup(e, d, nxt)
            plan_text = self.plan_text(e, notes_tx, vac_given, proc_names, fu_date, surgery_rec)
            note_short = self.short_note(e, age, st, lab_results, img_notes, status, notes_tx)
            allergies = "; ".join(f"{a['allergen']} ({a['reaction'].lower()}, {a['severity'].lower()})" for a in p["allergies"] if a["date"] <= d and
                                  a["status"] == "Active") or "No known allergies"
            MH_ROWS.append([_rec_ids.next(), p["user_id"], enc["encounter_id"], d.isoformat(), round(age, 1) if age >= 2 else round(age, 2),
                            visit_type, dept, comp_en, symptoms, dxi["name"], dxi["icd"], dxi["category"], severity, status,
                            onset.isoformat() if onset else "", "; ".join(pre_existing) or "None", prev, "", self.lifestyle(d),
                            allergies, f"{v['sbp']}/{v['dbp']}" if v else "", v["hr"] if v else "", v["temp"] if v else "",
                            v["rr"] if v else "", v["spo2"] if v else "", v["weight"] if v else "", v["height"] if v else "", v["bmi"] if v else "",
                            note_short, doc["doctor_id"], plan_text, fu_req, fu_date.isoformat() if fu_date else "", enc_status, admission_id])
            if dxi["category"] not in ("Preventive",) and key not in ("pregnancy", "newborn") and (not prev_dx or prev_dx[-1][0] != dxi["name"]):
                if key not in seen_keys or not dxi["chronic"]:
                    prev_dx.append((dxi["name"], d.year))
            seen_keys.add(key)
            # ---- admission record & discharge summary
            if e["admit"]:
                self.record_admission(e, enc, admission_id, doc, st, comp_en, lab_results, img_notes, proc_names, mm, disposition,
                                      surgery_rec, prev, v, fu_date, severity)
            # ---- referral
            if kind == "referral_src":
                link_src[e["link"]] = enc
            if e.get("link_target") and e["link_target"] in link_src:
                src = link_src[e["link_target"]]
                addl.add_referral(src, enc, dept, f"Evaluation and management of suspected {dxi['name'].lower()}", "Routine", "Completed")
            if kind in ("initial", "known_case") and key == "t2dm_eye":
                src = next((x for x in reversed(encs) if x["key"].startswith("t2dm")), None)
                if src:
                    addl.add_referral(src, enc, dept, "Diabetic retinopathy screening", "Routine", "Completed")
            # ---- notes JSON
            if kind in ("initial", "known_case", "complication", "exacerbation", "surgery", "delivery", "death", "brought_dead", "newborn") or \
                    (kind == "acute" and (e["admit"] or e["emergency"] or rng.random() < 0.35)) or \
                    (kind in ("followup", "antenatal", "checkup", "review") and rng.random() < config.CLINICAL_NOTE_SAMPLE_RATE * 0.5):
                addl.add_note(dict(user_id=p["user_id"], encounter_id=enc["encounter_id"], note_date=d.isoformat(),
                                   note_type=self.note_type(e), department=dept, author_doctor_id=doc["doctor_id"],
                                   patient_language=p["preferred_language"], statement_language=LANG_NAME[lang],
                                   informant="Self" if age >= 14 else rng.choice(["Mother", "Father"]),
                                   patient_statement_original=comp_orig, patient_statement_english=comp_en,
                                   subjective=f"{comp_en} {('Symptoms: ' + symptoms + '.') if symptoms != 'None' else ''}".strip(),
                                   objective=self.objective_text(v, lab_results, img_notes),
                                   assessment=f"{dxi['name']} ({dxi['icd']}) - {status.lower()}. Severity: {severity.lower()}.",
                                   plan=plan_text))
            # ---- billing
            self.bill(e, enc, doc, lab_codes, proc_names, mm, admission_id, surgery_rec, last_doc_visit, idx == 0)
            last_doc_visit[doc["doctor_id"]] = d
            encs.append(enc)
        # ---- post-processing: death, external vaccines, prescriptions sanity
        if self.p["death_date"]:
            mm.close_all(self.p["death_date"], "Discontinued - patient deceased")
            self.record_death(encs)
        for v, dose, d in self.external_vax:
            addl.add_vaccination(p, None, v, dose, d, rng, source="External - verified from immunisation card at registration")
        cutoff = self.p["death_date"]
        last_ok = min(cutoff or config.REFERENCE_DATE, config.REFERENCE_DATE).isoformat()
        meds.ROWS[first_rx:] = [r for r in meds.ROWS[first_rx:] if r[9] <= last_ok]   # e.g. TB continuation phase never started
        for r in meds.ROWS[first_rx:]:
            if cutoff and r[10] and date.fromisoformat(r[10]) > cutoff:
                r[10], r[13], r[16] = cutoff.isoformat(), "Discontinued", "Discontinued - patient deceased"
            elif r[10] and date.fromisoformat(r[10]) >= config.REFERENCE_DATE and r[13] == "Completed":
                r[13] = "Active"
                r[16] = "Short course in progress"
        # patient-level outputs
        self.p["encounters"] = len(encs)
        self.p["last_visit"] = encs[-1]["date"] if encs else None
        if encs:
            self.p["reg_date"] = encs[0]["date"]   # registration happens at the first visit
        self.p["chronic_dx"] = {k: (DX[k]["name"], c["first"]) for k, c in self.cond.items() if not k.startswith("_") and DX[k]["chronic"]}
        counts: dict[str, int] = {}
        for x in encs:
            if x["department"] in ("General Medicine", "Pediatrics", "Endocrinology", "Cardiology", "Nephrology", "Pulmonology"):
                counts[x["doctor_id"]] = counts.get(x["doctor_id"], 0) + 1
        docs = {d["doctor_id"]: d for d in DOCTORS}
        ranked = sorted(counts, key=lambda k: -counts[k])
        alive = self.p["death_date"] is None
        prim = next((k for k in ranked if not alive or docs[k]["doctor_status"] in ("Active", "On Leave")), None)
        if not prim:
            dept = "Pediatrics" if self.age(config.REFERENCE_DATE) < 14 else "General Medicine"
            pool = [x for x in DOCS_BY_DEPT[dept] if (not alive or x["doctor_status"] == "Active") and employed(x, self.p["last_visit"] or config.REFERENCE_DATE)]
            prim = (pool or DOCS_BY_DEPT[dept])[int(self.p["user_id"][3:]) % len(pool or DOCS_BY_DEPT[dept])]["doctor_id"]
        self.p["primary_doctor_id"] = prim

    # ---------------------------------------------------------------- per-encounter helpers
    def visit_type(self, e, d) -> str:
        k = e["kind"]
        if k == "death":
            return "Emergency Admission"
        if k == "brought_dead":
            return "Emergency"
        if k == "delivery":
            return "Maternity Admission"
        if k == "surgery":
            return "Day Care" if e["los"] == 0 else "Elective Admission"
        if e["admit"]:
            return "Emergency Admission" if e["emergency"] else "Elective Admission"
        if e["emergency"]:
            return "Emergency"
        if k == "followup":
            if date(2020, 4, 1) <= d <= date(2021, 12, 31) and self.rng.random() < 0.3:
                return "Teleconsultation"
            if d > date(2022, 1, 1) and self.rng.random() < 0.05:
                return "Teleconsultation"
            return "Follow-up"
        return {"review": "Follow-up", "postop": "Follow-up (post-operative)", "postnatal": "Follow-up (post-natal)", "resolution": "Follow-up",
                "checkup": "Routine Checkup", "antenatal": "Antenatal Visit", "newborn": "Newborn Examination", "well_child": "Vaccination / Well-baby Visit",
                "vax": "Vaccination", "preop": "Pre-operative Assessment", "referral_src": "OPD"}.get(k, "OPD")

    def labs_for(self, e, st) -> list[str]:
        rng, key, kind = self.rng, e["key"], e["kind"]
        dl = DX[key]["labs"]
        if kind in ("initial", "known_case", "complication", "exacerbation", "death"):
            return list(dl)
        if kind == "acute":
            p = 1.0 if e["admit"] else (0.8 if e["emergency"] else 0.45)
            return [c for c in dl if rng.random() < p]
        if kind == "followup":
            rules = {"t2dm": {"HBA1C": .75, "FBS": .6, "KFT": .3, "LIPID": .25}, "t2dm_neuro": {"HBA1C": .7, "FBS": .5, "B12": .2},
                     "t2dm_renal": {"HBA1C": .7, "KFT": .9, "UACR": .5, "ELEC": .5}, "t2dm_eye": {"HBA1C": .5}, "t1dm": {"HBA1C": .8, "FBS": .4},
                     "ckd3": {"KFT": 1, "ELEC": .8, "CBC": .4}, "ckd4": {"KFT": 1, "ELEC": .9, "CBC": .6, "CALCIUM": .3},
                     "ckd5": {"KFT": 1, "ELEC": 1, "CBC": .7}, "hypothyroid": {"TFT": .8}, "hyperthyroid": {"TFT": .9, "CBC": .3},
                     "htn": {"KFT": .25, "LIPID": .15, "ELEC": .1}, "hf": {"BNP": .4, "KFT": .6, "ELEC": .6}, "cad": {"LIPID": .4, "FBS": .2},
                     "dyslipidemia": {"LIPID": .7, "LFT": .2}, "tb": {"AFB": .35, "LFT": .4}, "hep_b": {"LFT": .6, "HBSAG": .1},
                     "cirrhosis": {"LFT": .8, "CBC": .6, "PTINR": .5}, "ra": {"CBC": .5, "LFT": .5, "ESR": .5}, "thalassemia": {"CBC": 1, "FERRITIN": .3},
                     "sickle_cell": {"CBC": .8}, "epilepsy": {"LFT": .15}, "bipolar": {"LFT": .3, "FBS": .2}}
            r = rules.get(key)
            if r:
                return [c for c, pr in r.items() if rng.random() < pr]
            if key in CANCERS:
                return [c for c, pr in {"CBC": .8, "LFT": .5, "KFT": .3}.items() if rng.random() < pr]
            return [c for c in dl if rng.random() < 0.2]
        if kind == "checkup":
            out = ["CBC", "FBS", "LIPID", "URINE"] if st["age"] >= 18 else ["CBC"]
            if st["sex"] == "Female" and rng.random() < 0.3:
                out.append("TFT")
            if rng.random() < 0.25:
                out.append("VITD")
            if st["age"] >= 40 and rng.random() < 0.3:
                out.append("HBA1C")
            if st["age"] >= 40 and rng.random() < 0.3:
                out.append("KFT")
            return out
        if kind == "antenatal":
            if e.get("antenatal_first"):
                return ["CBC", "FBS", "URINE", "TFT", "HBSAG"]
            if e.get("ga_weeks", 0) in range(22, 30):
                return ["OGTT", "CBC"]
            return ["CBC"] if rng.random() < 0.5 else []
        if kind == "preop":
            return ["CBC", "KFT", "FBS"] + (["PTINR"] if rng.random() < 0.6 else []) + (["ELEC"] if rng.random() < 0.5 else [])
        if kind in ("delivery",):
            return ["CBC"]
        if kind in ("review", "postop", "postnatal"):
            return ["CBC"] if rng.random() < 0.35 else []
        if kind == "resolution":
            return [c for c in dl if c in ("AFB", "TFT", "LFT")]
        return []

    def imaging_for(self, e) -> list[str]:
        rng, key, kind = self.rng, e["key"], e["kind"]
        im = DX[key]["imaging"]
        if kind in ("initial", "known_case", "complication", "exacerbation", "death"):
            return [c for c in im if rng.random() < (0.9 if e["admit"] or kind == "initial" else 0.6)]
        if kind == "acute":
            return [c for c in im if rng.random() < (0.85 if e["admit"] or e["emergency"] else 0.45)]
        if kind == "followup":
            fu = {"hf": ["ECHO"], "cad": ["ECHO"], "ckd3": ["USG_KUB"], "ckd4": ["USG_KUB"], "ca_breast": ["MAMMO"], "oa_knee": ["XR_KNEE"],
                  "osteoporosis": ["DEXA"], "fatty_liver": ["USG_ABD"], "hep_b": ["USG_ABD"], "cirrhosis": ["USG_ABD"], "ca_lung": ["CT_CHEST"],
                  "ca_colon": ["CT_ABD"]}.get(key, [])
            return [c for c in fu if rng.random() < 0.18]
        if kind == "antenatal" and e.get("ga_weeks", 0) in range(16, 36) and rng.random() < 0.6:
            return ["USG_OB"]
        return []

    def procedures_for(self, e, st) -> list[tuple[str, str]]:
        rng, key, kind = self.rng, e["key"], e["kind"]
        pr = DX[key]["procedures"]
        out = []
        if kind in ("initial", "known_case", "complication", "exacerbation", "acute", "death"):
            for c in pr:
                if c in ("CHEMO", "RT", "HD", "TRANSFUSION", "FACTOR8") and kind not in ("initial", "known_case", "death"):
                    continue
                if c == "CAG" and key != "mi" and rng.random() > 0.4:
                    continue
                if c == "CAST" and e["surgery"]:
                    continue
                if rng.random() < (0.95 if e["admit"] or c in ("SUTURE", "ASV", "ARV", "DRESSING", "TT", "PHOTO", "NEB", "BIOPSY", "BMA", "ECG") else 0.65):
                    out.append((c, ""))
        elif kind == "followup":
            first = self.cond.get(key, {}).get("first", e["date"])
            months = (e["date"] - first).days / 30.4
            if key == "ckd5":
                out.append(("HD", "Maintenance haemodialysis, 3 sessions per week; session documented on this visit"))
            if key in CANCERS and months <= 8:
                out.append(("CHEMO", f"Cycle at month {int(months) + 1} of planned treatment"))
            if key in ("ca_oral", "ca_cervix") and 1 <= months <= 4 and rng.random() < 0.5:
                out.append(("RT", "Adjuvant radiotherapy"))
            if key == "thalassemia":
                out.append(("TRANSFUSION", "Regular transfusion to keep pre-transfusion Hb above 9 g/dL"))
            if key == "hemophilia_a" and rng.random() < 0.5:
                out.append(("FACTOR8", "On-demand factor VIII for joint bleed"))
            if key in ("cad", "hf", "af", "htn") and rng.random() < (0.6 if key != "htn" else 0.2):
                out.append(("ECG", ""))
            if key in ("oa_knee", "cervical_spondylosis", "frozen_shoulder", "parkinsons") and rng.random() < 0.4:
                out.append(("PHYSIO", ""))
            if key in ("t2dm_eye", "glaucoma", "cataract") and rng.random() < 0.5:
                out.append(("FUNDUS" if key != "glaucoma" else "TONOMETRY", ""))
        elif kind in ("review",) and key == "fracture_radius" and not e.get("parent", {}).get("surgery"):
            out.append(("CAST", "Cast removed; mobilisation advised"))
        return out

    def record_surgery(self, e, enc, admission_id, surgeon, st) -> dict:
        rng = self.rng
        skey = e["surgery"]
        spec = SURGERIES[skey]
        dur = rng.randint(*spec["dur"])
        comp = rng.choice(spec["comps"]) if rng.random() < 0.08 else "None"
        if e.get("fatal"):
            comp = "Intra-/post-operative deterioration; patient did not survive the admission"
        name = spec["name"] + ((" (left eye)" if e.get("second_eye") else " (right eye)") if skey == "cataract" else "")
        recovery = "Deceased" if e.get("fatal") else ("Recovered" if comp == "None" else "Recovered after treatment of complication")
        if e.get("still_admitted"):
            recovery = "Recovering (inpatient)"
        sd = e["date"] + timedelta(days=(1 if (e["admit"] and e["kind"] != "surgery" and e["los"] >= 2 and not e["emergency"]) else 0))
        asa = "ASA I" if st["age"] < 40 and not self.cond else ("ASA II" if st["age"] < 65 else "ASA III")
        preop = (f"{asa}. Pre-anaesthetic check-up done. Investigations reviewed (CBC, KFT, blood sugar{', ECG' if st['age'] >= 40 else ''}). "
                 f"Informed written consent obtained. Fit for {spec['anes'].lower()}.")
        if e["kind"] != "surgery":
            preop = f"Emergency case. {asa}E. Rapid pre-operative assessment; consent obtained from patient/relative. " + ("Resuscitated before shifting to OT." if e.get("icu") else "")
        postop = (f"{spec['name']} performed uneventfully. Estimated blood loss minimal. " if comp == "None" else
                  f"{spec['name']} performed. Post-operative course complicated by {comp.lower()}, managed conservatively. ") + \
                 ("Shifted to ICU for monitoring. " if e.get("icu") else "Shifted to ward. ") + "Vitals stable; analgesia and antibiotics as per protocol."
        rec = dict(surgery_id=surg.new_surgery_id(), user_id=self.p["user_id"], encounter_id=enc["encounter_id"], admission_id=admission_id,
                   surgery_date=sd, key=skey, name=name, category=spec["cat"], reason=f"{DX[e['key']]['name']} ({DX[e['key']]['icd']})",
                   surgeon_id=surgeon["doctor_id"], emergency=e["kind"] != "surgery", duration=dur, anesthesia=spec["anes"], preop=preop, postop=postop,
                   complications=comp, recovery=recovery, discharge_date=enc["discharge_date"], not_before=self.p["reg_date"])
        if rec["emergency"]:
            rec["start_hint"] = rng.randint(1, 22) * 60
        surg.SURG.append(rec)
        return rec

    def record_admission(self, e, enc, admission_id, doc, st, complaint, lab_results, img_notes, proc_names, mm, disposition,
                         surgery_rec, prev, v, fu_date, severity):
        rng, p, key = self.rng, self.p, e["key"]
        dxi = DX[key]
        insured = p["insurance_provider"] != "Self-pay (no insurance)"
        ward = "ICU" if e["icu"] and e["los"] <= 2 else rng.choices(list(WARD), weights=[0.5, 0.3, 0.2] if insured else [0.75, 0.2, 0.05])[0]
        icu_days = max(1, min(e["los"], rng.randint(1, max(1, e["los"] // 2 + 1)))) if e["icu"] else 0
        e["ward"], e["icu_days"] = ward, icu_days
        adm_type = {"delivery": "Maternity", "surgery": "Day Care" if e["los"] == 0 else "Elective (planned surgery)"}.get(e["kind"], "Emergency" if e["emergency"] else "Elective")
        cond_in = "Critical" if e["icu"] or e.get("fatal") else ("Serious" if severity == "Severe" else "Stable")
        tx = []
        if surgery_rec:
            tx.append(f"{surgery_rec['name']} on {surgery_rec['surgery_date'].isoformat()}")
        tx += [f"{n}" for n in proc_names if not surgery_rec or n != surgery_rec["name"]][:3]
        if e["icu"]:
            tx.append(f"ICU care for {icu_days} day(s)")
        tx.append("IV fluids, analgesia and supportive care")
        dis_cond = {"Expired": "Deceased", "LAMA": "Left against medical advice - condition not improved", "Transferred": "Transferred in stable condition",
                    "Discharged": "Improved, stable" if not e.get("still_admitted") else "Currently admitted"}[disposition]
        if disposition == "Discharged" and dxi["chronic"]:
            dis_cond = "Stable"
        status = {"Expired": "Expired", "LAMA": "Discharged against medical advice", "Transferred": "Transferred to another facility",
                  "Discharged": "Discharged" if not e.get("still_admitted") else "Admitted (ongoing)"}[disposition]
        instructions = self.discharge_instructions(e, disposition)
        adm.add_admission(dict(admission_id=admission_id, user_id=p["user_id"], encounter_id=enc["encounter_id"], admission_date=e["date"].isoformat(),
                               discharge_date="" if e.get("still_admitted") else enc["discharge_date"].isoformat(), admission_type=adm_type,
                               admission_reason=complaint, department=enc["department"], diagnosis=dxi["name"], diagnosis_code=dxi["icd"],
                               attending_doctor_id=doc["doctor_id"], ward_type=ward if not e["icu"] else f"ICU then {ward if ward != 'ICU' else 'General ward'}",
                               icu_stay="Yes" if e["icu"] else "No", icu_days=icu_days, length_of_stay_days=e["los"], admission_condition=cond_in,
                               treatment_summary="; ".join(tx), discharge_condition=dis_cond, discharge_instructions=instructions,
                               follow_up_date=fu_date.isoformat() if fu_date and disposition == "Discharged" else "", admission_status=status,
                               surgery_ids=surgery_rec["surgery_id"] if surgery_rec else ""))
        if e.get("still_admitted"):
            return
        inv = []
        for code, rows in lab_results.items():
            ab = [f"{r[0]} {r[1]} {r[2]} ({r[5]})".replace("  ", " ") for r in rows if r[4] not in ("N",)]
            inv.append(f"{code}: " + ("; ".join(ab[:4]) if ab else "within normal limits"))
        dis_meds = [f"{r[3]} {r[5]} - {r[7]}" for r in mm.active.values()]
        dis_meds += [f"{r[3]} {r[5]} - {r[7]} until {r[10]}" for r in meds.ROWS[-12:] if r[2] == enc["encounter_id"] and r[10]
                     and date.fromisoformat(r[10]) > enc["discharge_date"]]
        exam = (f"BP {v['sbp']}/{v['dbp']} mmHg, pulse {v['hr']}/min, temperature {v['temp']} °C, RR {v['rr']}/min, SpO2 {v['spo2']}%. "
                if v else "") + self.exam_findings(key)
        course = self.hospital_course(e, surgery_rec, disposition, icu_days)
        adm.add_summary(dict(
            patient_id=p["user_id"], patient_name=f"{p['first']} {p['last']}", age_at_admission=self.age_str(e["date"]), gender=p["gender"],
            admission_id=admission_id, encounter_id=enc["encounter_id"], admission_date=e["date"].isoformat(), discharge_date=enc["discharge_date"].isoformat(),
            admission_type=adm_type, department=enc["department"], presenting_complaints=complaint, relevant_previous_medical_history=prev,
            known_allergies=[a["allergen"] for a in p["allergies"] if a["date"] <= e["date"] and a["status"] == "Active"] or ["No known allergies"],
            examination_findings=exam, investigations_performed=inv + img_notes, confirmed_diagnosis=f"{dxi['name']} ({dxi['icd']})",
            treatment_provided="; ".join(tx), surgery=(dict(surgery_id=surgery_rec["surgery_id"], name=surgery_rec["name"], date=surgery_rec["surgery_date"].isoformat(),
                                                            surgeon_id=surgery_rec["surgeon_id"], complications=surgery_rec["complications"]) if surgery_rec else None),
            hospital_course=course, condition_at_discharge=dis_cond, discharge_disposition=status,
            discharge_medications=dis_meds if disposition not in ("Expired",) else [], follow_up_instructions=instructions,
            follow_up_date=fu_date.isoformat() if fu_date and disposition == "Discharged" else None, responsible_doctor_id=doc["doctor_id"],
            responsible_doctor_name=doc["doctor_name"], record_note="Synthetic record generated for chatbot testing - not real patient data."))

    def record_death(self, encs):
        p, rng = self.p, self.rng
        D = p["death_date"]
        fk = getattr(self, "final_key", "sepsis")
        texts = {
            "mi": "Cardiogenic shock following acute myocardial infarction", "hf": "Acute decompensated heart failure with cardiogenic shock",
            "stroke": "Massive ischaemic stroke with cerebral oedema", "copd_exac": "Acute hypercapnic respiratory failure due to COPD exacerbation",
            "pneumonia": "Respiratory failure due to severe pneumonia", "ckd5": "End-stage kidney disease with hyperkalaemia and uraemia",
            "sepsis": "Septic shock with multi-organ dysfunction", "dengue": "Dengue shock syndrome", "malaria_falc": "Severe falciparum malaria with multi-organ failure",
            "covid": "Severe COVID-19 pneumonia with acute respiratory distress syndrome", "polytrauma": "Haemorrhagic shock due to multiple injuries (road traffic accident)",
            "cirrhosis": "Hepatic encephalopathy with variceal bleed due to alcoholic cirrhosis",
        }
        primary = texts.get(fk) or f"Progressive metastatic {DX[fk]['name'].lower()}"
        if fk == "pneumonia" and any(k in self.cond for k in ("alzheimers", "parkinsons")):
            nk = "alzheimers" if "alzheimers" in self.cond else "parkinsons"
            primary = f"Aspiration pneumonia with respiratory failure in advanced {DX[nk]['name']}"
        contrib = [DX[k]["name"] for k, c in self.cond.items() if not k.startswith("_") and DX[k]["chronic"] and k != fk and c["onset"] <= D
                   and (c["resolved"] is None or c["resolved"] > D)]
        last = encs[-1] if encs else None
        hosp = ""
        doc_id = ""
        dtype = "Reported (out-of-hospital) death"
        if self.death_event and self.death_event["kind"] == "death" and last and last["key"] == fk and last.get("discharge_date") == D:
            hosp = ""  # filled with admission id below
            dtype = "In-hospital death"
            doc_id = last["doctor_id"]
        elif self.death_event and self.death_event["kind"] == "brought_dead" and last:
            dtype = "Brought dead to Emergency Department"
            doc_id = last["doctor_id"]
        if dtype == "In-hospital death":
            hosp = adm.ADMISSIONS[-1][0] if adm.ADMISSIONS and adm.ADMISSIONS[-1][1] == p["user_id"] else ""
        place = p.get("death_place", "Home")
        if dtype == "Reported (out-of-hospital) death":
            place = place if "In-hospital" not in place else "Home"
            summary = (f"Death reported by family on {D.isoformat()} ({place.lower()}); last seen at this hospital on "
                       f"{last['date'].isoformat() if last else 'registration'}. Recorded cause as per death certificate: {primary}.")
        elif dtype == "Brought dead to Emergency Department":
            summary = f"Patient brought to Emergency Department with no signs of life on {D.isoformat()}. Declared dead after ECG confirmation. Probable cause: {primary}."
        else:
            summary = (f"Admitted on {last['date'].isoformat()} with {DX[fk]['name'].lower()}. Despite {'ICU care and ' if self.death_event.get('icu') else ''}"
                       f"maximal medical management the patient deteriorated and was declared dead on {D.isoformat()}. Cause of death: {primary}.")
        adm.add_mortality(dict(user_id=p["user_id"], date_of_death=D.isoformat(), age_at_death=p["age_at_death"], primary_cause=primary,
                               contributing_conditions="; ".join(contrib) or "None documented", place_of_death=place, death_type=dtype,
                               hospitalization_id=hosp, attending_doctor_id=doc_id, death_summary=summary))
        p["primary_cause"] = primary

    def bill(self, e, enc, doc, lab_codes, proc_names, mm, admission_id, surgery_rec, last_doc_visit, first_visit):
        rng, d = self.rng, e["date"]
        f = inflation_factor(d)
        ch, services = {}, []
        fee = doc["consultation_fee"] or 800
        if e["kind"] == "brought_dead":
            ch["other"] = round(500 * f)
            services.append("Emergency assessment and death certification")
        elif e["emergency"] and not e["admit"]:
            ch["consultation"] = round(1000 * f)
            services.append("Emergency consultation")
        elif e["admit"]:
            ch["consultation"] = round(fee * max(1, e["los"]) * 0.8 * f)
            services.append(f"Inpatient doctor visits x{max(1, e['los'])}")
        elif e["kind"] in ("well_child", "vax"):
            ch["consultation"] = 0
        else:
            prev = last_doc_visit.get(doc["doctor_id"])
            if prev and (d - prev).days <= 7:
                ch["consultation"] = 0
                services.append("Follow-up consultation (free within 7 days)")
            else:
                ch["consultation"] = round(fee * (0.5 if e["kind"] in ("followup", "review", "postop", "postnatal", "resolution") else 1) * f)
                services.append("Consultation")
        if first_visit:
            ch["other"] = ch.get("other", 0) + round(300 * f)
            services.append("New patient registration")
        if lab_codes:
            ch["lab"] = round(sum(TEST_PRICE[c] for c in lab_codes) * f)
            services.append("Laboratory: " + ", ".join(lab_codes))
        n_img = sum(1 for r in addl.IMAGING_ROWS[-6:] if r[2] == enc["encounter_id"])
        if n_img:
            ch["imaging"] = round(sum(IMAGING[c][5] for c in self.imaging_last(enc)) * f)
            services.append(f"Imaging x{n_img}")
        procs = [r for r in addl.PROC_ROWS[-8:] if r[2] == enc["encounter_id"]]
        if procs:
            ch["procedure"] = round(sum(PROCEDURES[r[4]][4] for r in procs) * f)
            services.append("Procedures: " + ", ".join(r[5] for r in procs[:3]))
        rx = [r for r in meds.ROWS[-15:] if r[2] == enc["encounter_id"]]
        if rx or mm.active:
            ch["pharmacy"] = round((len(rx) * rng.randint(120, 650) + (len(mm.active) * 350 if e["kind"] == "followup" else 0)) * f)
            if ch["pharmacy"]:
                services.append("Pharmacy")
        if e["admit"]:
            icu_days = e.get("icu_days", 0)
            ward = e.get("ward", "General ward")
            rate = WARD.get(ward, 2000)
            stay = max(1, e["los"])
            ch["room"] = round(rate * max(0, stay - icu_days) * f)
            ch["icu"] = round(ICU_RATE * icu_days * f)
            ch["other"] = ch.get("other", 0) + round(NURSING_RATE * stay * f)
            ch["pharmacy"] = ch.get("pharmacy", 0) + round(stay * rng.randint(1200, 3500) * f)
            services.append(f"{ward if ward != 'ICU' else 'ICU'} stay ({stay} day(s)), nursing")
            if surgery_rec:
                spec = SURGERIES[surgery_rec["key"]]
                base = rng.randint(*spec["charge"])
                ch["surgery"] = round(base * 0.65 * f)
                ch["ot"] = round(base * 0.2 * f)
                ch["anesthesia"] = 0 if "local" in spec["anes"].lower() or "topical" in spec["anes"].lower() else round(base * 0.15 * f)
                services.append(f"Surgery: {surgery_rec['name']} (surgeon, OT, anaesthesia)")
        if e["vaccines"]:
            vc = 0
            for vname, _dose in e["vaccines"]:
                if vname == "COVID-19 vaccine":
                    vc += 780 if date(2021, 5, 1) <= d <= date(2022, 12, 31) else 0
                elif vname.startswith("Influenza"):
                    vc += round(1200 * f)
                else:
                    vc += round(100 * f)
            ch["vaccination"] = vc
            services.append("Vaccination: " + ", ".join(v for v, _ in e["vaccines"]))
        addl.add_bill(enc, {k: int(v) for k, v in ch.items()}, services, self.p, admission_id, rng)

    def imaging_last(self, enc):
        codes = []
        names = {v[2]: k for k, v in IMAGING.items()}
        for r in addl.IMAGING_ROWS[-6:]:
            if r[2] == enc["encounter_id"]:
                codes.append(names[r[6]])
        return codes

    # ---------------------------------------------------------------- text helpers
    def complaint(self, e, age) -> tuple[str, str, str]:
        rng, key, kind = self.rng, e["key"], e["kind"]
        lang = weighted(rng, STATEMENT_LANG.get(self.p["preferred_language"], {"en": 1.0}))
        keys = DX[key]["complaints"]
        if kind in ("followup", "resolution"):
            o, en = statement(["followup"], lang, 0)
            return o, f"Follow-up visit for {DX[key]['name'].lower()}.", lang
        if kind in ("postop", "postnatal", "review"):
            o, en = statement(["followup"], lang, 0)
            what = {"postop": "post-operative review", "postnatal": "post-natal check-up"}.get(kind, f"review after treatment of {DX[key]['name'].lower()}")
            return o, f"Scheduled {what}.", lang
        if kind == "preop":
            o, _ = statement(["followup"], lang, 0)
            return o, f"Pre-operative assessment before planned surgery for {DX[key]['name'].lower()}.", lang
        if kind in ("well_child", "newborn"):
            o, _ = statement(["checkup"], lang, 0)
            return o, ("Newborn examination after birth." if kind == "newborn" else "Scheduled immunisation and growth check."), lang
        if kind == "vax":
            o, _ = statement(["checkup"], lang, 0)
            return o, "Visit for vaccination.", lang
        if kind == "brought_dead":
            return "Brought by relatives - unresponsive.", "Brought to emergency unresponsive, with no signs of life.", "en"
        if kind == "surgery":
            o, _ = statement(["followup"], lang, 0)
            return o, f"Admitted for planned {SURGERIES[e['surgery']]['name'].lower()} ({DX[key]['name'].lower()}).", lang
        if kind == "delivery":
            o, _ = statement(["pregnancy_check"], lang, 0)
            return o, "Labour pains at term pregnancy.", lang
        if kind == "known_case":
            o, en = statement(keys[:1] or ["followup"], lang, rng.randint(1, 6), "months")
            return o, f"Known case of {DX[key]['name'].lower()} (diagnosed elsewhere) - continuing care. " + en, lang
        chronic = DX[key]["chronic"] and kind in ("initial", "complication")
        unit = rng.choice(["weeks", "months"]) if chronic else "days"
        n = rng.randint(2, 6) if unit != "days" else rng.randint(1, 7)
        if key in ("mi", "stroke", "polytrauma", "snakebite", "concussion", "open_wound", "burn", "dog_bite", "febrile_seizure", "fracture_hip",
                   "fracture_tibia", "fracture_radius", "ankle_sprain", "appendicitis", "kidney_stone"):
            n = 1
        o, en = statement(keys[:2] or ["checkup"], lang, n, unit)
        return o, en, lang

    def onset_for(self, e):
        c = self.cond.get(e["key"])
        if c and DX[e["key"]]["chronic"]:
            return c["onset"]
        if e["kind"] in ("acute", "exacerbation", "death", "initial", "complication"):
            return e["date"] - timedelta(days=self.rng.randint(0, 5))
        if e["kind"] in ("review", "postop") and e.get("parent"):
            return e["parent"]["date"]
        if e["kind"] in ("antenatal", "delivery", "postnatal") and e.get("pregnancy"):
            return e["pregnancy"][0]
        if e.get("pregnancy"):
            return e["pregnancy"][0]
        return None

    def severity(self, e, st) -> str:
        if e.get("fatal") or (e["icu"] and e["admit"]):
            return "Critical"
        base = DX[e["key"]]["severity"]
        if e["kind"] in ("followup", "checkup", "well_child", "vax", "review", "postop", "postnatal", "antenatal", "preop", "resolution", "newborn"):
            return "Mild" if base in ("Mild", "Moderate") or self.rng.random() < 0.5 else "Moderate"
        if e["admit"]:
            return "Severe" if base in ("Severe", "Critical") else "Moderate"
        return "Moderate" if base == "Critical" else base

    def condition_status(self, e, st, lab_results) -> str:
        key, kind, d, rng = e["key"], e["kind"], e["date"], self.rng
        if e.get("fatal"):
            return "Fatal"
        if kind == "initial" or kind == "complication":
            return "Newly diagnosed" if DX[key]["chronic"] else "Active"
        if kind == "known_case":
            return "Known case - continuing treatment"
        if kind == "resolution":
            return "Resolved - treatment completed (cured)" if key == "tb" else "Resolved"
        if kind in ("acute", "exacerbation"):
            return "Active - admitted" if e["admit"] else "Active"
        if kind in ("review", "postop", "postnatal"):
            return "Resolved" if rng.random() < 0.7 else "Improving"
        if kind in ("checkup", "well_child", "vax", "newborn"):
            return "Healthy - no active complaint" if kind != "vax" else "Not applicable"
        if kind in ("antenatal",):
            return "Ongoing pregnancy - normal progress" if key == "pregnancy" else "Active"
        if kind == "delivery":
            return "Delivered"
        if kind == "preop":
            return "Awaiting surgery"
        if kind == "surgery":
            return "Operated - recovering"
        if kind == "referral_src":
            return "Provisional - referred to specialist"
        if kind == "followup":
            if key.startswith("t2dm") or key == "t1dm":
                a = st.get("hba1c")
                if a is None:
                    return "Stable"
                return "Controlled" if a < 7 else ("Suboptimally controlled" if a < 8 else "Uncontrolled")
            if key == "htn":
                return "Uncontrolled" if st.get("bp_high") else "Controlled"
            if key in ("ckd3", "ckd4", "ckd5"):
                return "Progressive" if rng.random() < 0.4 else "Stable"
            if key in CANCERS:
                c = self.cond[key]
                if self.p["death_date"] and (self.p["death_date"] - d).days < 365:
                    return "Progressive disease"
                return "In remission" if c.get("remission") and d >= c["remission"] else "On active treatment"
            if key == "hypothyroid":
                return "Stable on treatment" if not st.get("tsh_off") else "Suboptimally controlled (dose adjusted)"
            return rng.choices(["Stable", "Improving", "Worsening"], weights=[0.7, 0.2, 0.1])[0]
        return "Active"

    def disposition(self, e) -> tuple[str, str]:
        if e.get("fatal"):
            return ("Expired", "Expired" if e["kind"] == "death" else "Brought dead")
        if not e["admit"]:
            return ("", "Completed (teleconsultation)" if False else "Completed")
        if e.get("still_admitted"):
            return ("Discharged", "In progress - patient admitted")
        r = self.rng.random()
        if r < 0.03 and e["kind"] not in ("surgery", "delivery"):
            return ("LAMA", "Discharged against medical advice")
        if r < 0.05 and e["kind"] not in ("surgery", "delivery") and e["icu"]:
            return ("Transferred", "Transferred to another facility")
        return ("Discharged", "Completed - discharged")

    def next_same(self, idx, key):
        for e in self.final[idx + 1:]:
            if e["key"] == key or (key.startswith("t2dm") and e["key"].startswith("t2dm")):
                return e
        return None

    def followup(self, e, d, nxt):
        if e.get("fatal") or e["kind"] in ("brought_dead",):
            return "No", None
        lim = self.p["death_date"]
        if nxt and (nxt["date"] - d).days <= 550:
            return "Yes", nxt["date"]
        if DX[e["key"]]["chronic"] and e["kind"] not in ("resolution",) and not (self.cond.get(e["key"]) or {}).get("resolved"):
            lo, hi = DX[e["key"]]["followup_months"]
            fd = d + timedelta(days=int(self.rng.uniform(lo, hi) * 30.4))
            if lim and fd >= lim:
                return "No", None
            return "Yes", fd
        if e["kind"] in ("acute", "exacerbation") and (e["admit"] or self.rng.random() < 0.3):
            fd = d + timedelta(days=(e["los"] or 0) + self.rng.randint(7, 14))
            if lim and fd >= lim:
                return "No", None
            return "Yes", fd
        return "No", None

    def lifestyle(self, d: date) -> str:
        p = self.p
        a = self.age(d)
        if a < 15:
            return f"Child - diet: {p['diet'].lower()}; school-going: {'yes' if a >= 4 else 'no'}; passive smoke exposure: {'yes' if p['smoking'] == 'Current' else 'no'}"
        if p["smoking"] == "Never" or a < p["smoke_start_age"]:
            smk = "Never smoked"
        elif p["smoking"] == "Former" and a >= p["smoke_quit_age"]:
            smk = f"Former smoker (quit around age {p['smoke_quit_age']})"
        else:
            smk = f"Current smoker (~{8 + (p['smoke_start_age'] % 10)} cigarettes/day)"
        alc = {"None": "No alcohol", "Occasional": "Occasional alcohol", "Regular": "Regular alcohol use"}[p["alcohol"]] if a >= 18 else "No alcohol"
        tob = "chews tobacco" if p["tobacco_chewing"] and a >= 18 else "no tobacco chewing"
        return f"{smk}; {alc}; {tob}; physical activity: {p['activity'].lower()}; diet: {p['diet'].lower()}; occupation: {p['occupation'].lower()}"

    def age_str(self, d: date) -> str:
        from .util import age_label
        return age_label(self.dob, d)

    def plan_text(self, e, notes_tx, vac, procs, fu_date, surgery_rec) -> str:
        parts = []
        if surgery_rec:
            parts.append(f"{surgery_rec['name']} performed")
        parts += notes_tx
        if procs:
            parts.append("Procedures: " + ", ".join(dict.fromkeys(procs)))
        if vac:
            parts.append("Vaccines given: " + ", ".join(vac))
        adv = {"t2dm": "Diabetic diet, daily walk 30 min, foot care", "htn": "Low-salt diet, home BP monitoring", "ckd3": "Avoid NSAIDs, protein-moderate diet",
               "asthma": "Inhaler technique reviewed, avoid triggers", "copd": "Smoking cessation advised, pulmonary rehabilitation",
               "dengue": "Oral fluids, watch for warning signs (bleeding, abdominal pain)", "pregnancy": "Iron/folic acid/calcium, fetal movement monitoring",
               "gdm": "Diabetic diet, glucose monitoring", "oa_knee": "Weight reduction, quadriceps exercises", "gerd": "Avoid late meals, elevate head end"}
        if e["key"] in adv:
            parts.append(adv[e["key"]])
        if fu_date:
            parts.append(f"Review on {fu_date.isoformat()}")
        return "; ".join(parts) or "Symptomatic care; review if symptoms persist"

    def short_note(self, e, age, st, lab_results, img_notes, status, notes_tx) -> str:
        p = self.p
        who = f"{self.age_str(e['date'])} old {p['gender'].lower()}"
        known = [DX[k]["name"] for k, c in self.cond.items() if not k.startswith("_") and DX[k]["chronic"] and c["first"] < e["date"] and k != e["key"]
                 and (c["resolved"] is None or c["resolved"] > e["date"])][:3]
        bits = [f"{who}{', known case of ' + ', '.join(known) if known else ''}."]
        kind = e["kind"]
        dxn = DX[e["key"]]["name"]
        bits.append({"followup": f"Seen for follow-up of {dxn}.", "initial": f"Diagnosed with {dxn}.", "known_case": f"Registered for continuing care of {dxn}.",
                     "acute": f"Presented with {dxn.lower()}.", "exacerbation": f"Acute exacerbation: {dxn}.", "surgery": f"Admitted for planned surgery ({dxn}).",
                     "delivery": f"Admitted in labour; {dxn.lower()}.", "death": f"Admitted in critical condition with {dxn.lower()}.",
                     "checkup": "Routine health check-up.", "antenatal": f"Antenatal visit at about {e.get('ga_weeks', '?')} weeks.",
                     "well_child": "Well-baby visit; growth and development appropriate.", "newborn": "Healthy term newborn; examination normal.",
                     "vax": "Vaccination visit.", "complication": f"New complication identified: {dxn}.", "preop": "Pre-operative evaluation.",
                     "postop": "Post-operative review; wound healthy.", "postnatal": "Post-natal review; mother and baby well.",
                     "review": "Review after treatment.", "resolution": f"{dxn}: treatment completed.", "brought_dead": "Brought dead.",
                     "referral_src": f"Evaluated for symptoms suggestive of {dxn.lower()}; referred to specialist."}.get(kind, ""))
        for code, rows in list(lab_results.items())[:2]:
            ab = [f"{r[0]} {r[1]}{(' ' + r[2]) if r[2] else ''} ({r[5].lower()})" for r in rows if r[4] != "N"][:2]
            if ab:
                bits.append("Labs: " + "; ".join(ab) + ".")
        if img_notes:
            bits.append(img_notes[0].split(": ", 1)[-1])
        if notes_tx:
            bits.append(notes_tx[0] + ".")
        bits.append(f"Status: {status.lower()}.")
        return " ".join(b for b in bits if b)

    def objective_text(self, v, lab_results, img_notes) -> str:
        s = f"BP {v['sbp']}/{v['dbp']} mmHg, HR {v['hr']}/min, Temp {v['temp']} °C, RR {v['rr']}/min, SpO2 {v['spo2']}%, weight {v['weight']} kg." if v else "Teleconsultation - vitals not recorded."
        for code, rows in lab_results.items():
            s += f" {code}: " + ", ".join(f"{r[0]} {r[1]}{(' ' + r[2]) if r[2] else ''}" for r in rows[:4]) + "."
        if img_notes:
            s += " " + " ".join(img_notes[:2])
        return s

    def note_type(self, e) -> str:
        return {"death": "Admission and death note", "brought_dead": "Emergency death note", "surgery": "Admission / operative note",
                "delivery": "Labour and delivery note", "exacerbation": "Emergency note", "newborn": "Newborn examination note",
                "followup": "Progress note (OPD follow-up)", "antenatal": "Antenatal note", "checkup": "Health check-up note"}.get(
            e["kind"], "Emergency note" if e["emergency"] else ("Admission note" if e["admit"] else "OPD consultation note"))

    def exam_findings(self, key) -> str:
        return {"pneumonia": "Bronchial breath sounds and crepitations in the right infra-axillary area.", "copd_exac": "Bilateral wheeze, prolonged expiration.",
                "asthma_exac": "Bilateral polyphonic wheeze; using accessory muscles.", "hf": "Raised JVP, bilateral basal crepitations, pedal oedema.",
                "mi": "Diaphoretic; S1 S2 heard; no murmur.", "stroke": "Right hemiparesis (power 2/5), facial deviation, aphasia.",
                "appendicitis": "Tenderness and guarding at McBurney's point.", "cholecystitis": "Right hypochondrial tenderness, Murphy's sign positive.",
                "dengue": "Flushed facies; no bleeding manifestations; tourniquet test negative.", "fracture_hip": "Shortened, externally rotated left lower limb.",
                "fracture_tibia": "Swelling and deformity of the leg; distal pulses palpable.", "delivery_cs": "Term pregnancy in labour.",
                "delivery_normal": "Term pregnancy in active labour; cephalic presentation.", "sepsis": "Drowsy, cold peripheries, tachypnoeic.",
                "polytrauma": "GCS 9/15; multiple abrasions; abdominal tenderness.", "ckd5": "Pallor, pedal oedema, uraemic odour.",
                "cirrhosis": "Icterus, ascites, flapping tremor.", "covid": "Bilateral crepitations; tachypnoea."}.get(key, "General examination otherwise unremarkable.")

    def hospital_course(self, e, surgery_rec, disposition, icu_days) -> str:
        key = e["key"]
        dxn = DX[key]["name"].lower()
        if disposition == "Expired":
            return f"Managed for {dxn}{' in ICU' if e['icu'] else ''}. Condition progressively worsened despite treatment; declared dead on {(e['date'] + timedelta(days=e['los'])).isoformat()}."
        s = f"Admitted with {dxn}. "
        if icu_days:
            s += f"Required ICU care for {icu_days} day(s). "
        if surgery_rec:
            s += f"Underwent {surgery_rec['name'].lower()} on {surgery_rec['surgery_date'].isoformat()}. "
            if surgery_rec["complications"] != "None":
                s += f"Post-operative complication ({surgery_rec['complications'].lower()}) was identified and managed. "
        s += {"dengue": "Platelet count monitored daily; nadir followed by recovery with supportive care. ",
              "pneumonia": "Treated with IV antibiotics; fever settled and oxygen requirement resolved. ",
              "malaria_falc": "Treated with IV artesunate followed by oral ACT; parasite clearance documented. "}.get(key, "Responded to treatment. ")
        s += {"LAMA": "Patient/relatives chose to leave against medical advice despite counselling.",
              "Transferred": "Transferred to a higher-centre facility for specialised care at family's request."}.get(disposition, "Discharged in stable condition.")
        return s

    def discharge_instructions(self, e, disposition) -> str:
        if disposition == "Expired":
            return "Not applicable"
        key = e["key"]
        base = {"mi": "Take antiplatelets without interruption; cardiac rehabilitation; avoid exertion for 4 weeks",
                "hf": "Daily weight; fluid restriction 1.5 L/day; low-salt diet", "dengue": "Oral fluids; repeat CBC if bleeding or abdominal pain",
                "delivery_cs": "Wound care; avoid lifting heavy weights for 6 weeks; exclusive breastfeeding",
                "delivery_normal": "Perineal hygiene; exclusive breastfeeding; iron supplements",
                "appendicitis": "Wound care; light diet; avoid heavy lifting for 2 weeks", "copd_exac": "Inhalers as prescribed; stop smoking",
                "asthma_exac": "Controller inhaler daily; carry reliever inhaler", "fracture_hip": "Walker-assisted mobilisation; DVT prophylaxis; physiotherapy",
                "stroke": "Physiotherapy; secondary prevention medications; BP control"}.get(key, "Medications as prescribed; return if symptoms recur")
        return base + "; review in OPD as scheduled"


def simulate(patients: list[dict]) -> None:
    init_indexes()
    for p in patients:
        j = Journey(p)
        j.plan()
        j.finalize()
        j.build()


def patch_family_history(patients: list[dict]) -> None:
    """Fill the family_medical_history column (needs relatives' journeys, so it runs last)."""
    by_user: dict[str, list] = {}
    for p in patients:
        by_user[p["user_id"]] = p.get("family_rows", [])
    for row in MH_ROWS:
        vd = row[3]
        fr = [f for f in by_user.get(row[1], []) if not f.get("onset") or f["onset"] <= vd]
        row[FAMILY_COL] = "; ".join(f"{f['relationship']}: {f['condition']}" + (f" (age {f['age']})" if f.get("age") else "") for f in fr[:6]) \
            or "No significant family history reported"


def write():
    write_csv(MH_ROWS, MH_COLS, "medical_history.csv")
