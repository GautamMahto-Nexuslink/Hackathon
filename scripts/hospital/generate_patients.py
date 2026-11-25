"""Patients: demographics, households/relationships, lifestyle, allergies, family history, mortality plan."""
from __future__ import annotations

from datetime import date, timedelta

from faker import Faker

from . import config, names
from .util import add_years, age_on, rand_date, rng_for, weighted, write_csv

INSURERS = [
    "Suraksha General Health Insurance (Synthetic)", "Aarogya Shield Insurance Co. (Synthetic)", "Bharat Kavach Health (Synthetic)",
    "Jeevan Raksha Mediclaim (Synthetic)", "Neelkamal Health Assurance (Synthetic)",
]
GOVT_SCHEME = "Mahatma Arogya Yojana - State Scheme (Synthetic)"
SELF_PAY = "Self-pay (no insurance)"

OCCUPATIONS = [
    ("Software Engineer", 6, "desk"), ("School Teacher", 4, "desk"), ("Farmer", 5, "farm"), ("Driver", 4, "driver"), ("Shopkeeper", 5, "general"),
    ("Factory Worker", 6, "manual"), ("Homemaker", 12, "general"), ("Business Owner", 4, "general"), ("Electrician", 2, "manual"),
    ("Construction Worker", 4, "manual"), ("Bank Employee", 3, "desk"), ("Government Employee", 4, "desk"), ("Sales Executive", 4, "desk"),
    ("Security Guard", 3, "night"), ("Tailor", 2, "general"), ("Mechanic", 3, "manual"), ("Auto-rickshaw Driver", 3, "driver"),
    ("Police Constable", 1.5, "general"), ("Cook / Chef", 2, "general"), ("Delivery Executive", 2.5, "driver"), ("Advocate", 1, "desk"),
    ("Accountant", 3, "desk"), ("Plumber", 1.5, "manual"), ("Domestic Worker", 3, "manual"), ("Civil Engineer", 2, "desk"),
    ("Nurse", 1.5, "night"), ("Call Centre Executive", 2, "night"), ("Daily Wage Labourer", 3, "manual"), ("IT Support Technician", 2, "desk"),
]

ALLERGENS = [
    ("Penicillin", "Drug", ["Urticarial rash", "Angioedema", "Anaphylaxis"], "penicillin"),
    ("Sulfonamides (sulfa drugs)", "Drug", ["Maculopapular rash", "Fever with rash"], "sulfa"),
    ("NSAIDs (ibuprofen, diclofenac)", "Drug", ["Urticaria", "Wheeze / bronchospasm", "Facial swelling"], "nsaid"),
    ("Aspirin", "Drug", ["Wheeze / bronchospasm", "Urticaria"], "aspirin"),
    ("Iodinated contrast media", "Drug", ["Urticaria", "Nausea and flushing"], "contrast"),
    ("Peanut", "Food", ["Urticaria", "Lip swelling", "Anaphylaxis"], None),
    ("Shellfish (prawns)", "Food", ["Urticaria", "Vomiting", "Angioedema"], None),
    ("Egg", "Food", ["Eczema flare", "Urticaria"], None),
    ("Cow's milk protein", "Food", ["Vomiting", "Eczema flare", "Blood in stools (infant)"], None),
    ("House dust mite", "Environmental", ["Sneezing and rhinitis", "Wheeze"], None),
    ("Pollen (Parthenium)", "Environmental", ["Allergic rhinitis", "Contact dermatitis"], None),
    ("Latex", "Environmental", ["Contact dermatitis", "Urticaria"], None),
    ("Bee / wasp sting", "Environmental", ["Local swelling", "Anaphylaxis"], None),
]

FAMILY_CONDITIONS = [
    ("Hypertension", "htn", (35, 70)), ("Type 2 diabetes mellitus", "t2dm", (35, 70)), ("Coronary artery disease", "cad", (45, 75)),
    ("Stroke", "stroke", (55, 82)), ("Breast cancer", "ca_breast", (40, 70)), ("Prostate cancer", "ca_prostate", (60, 80)),
    ("Colorectal cancer", "ca_colon", (50, 78)), ("Asthma", "asthma", (5, 40)), ("Hypothyroidism", "hypothyroid", (25, 60)),
    ("Chronic kidney disease", "ckd3", (50, 78)), ("Epilepsy", "epilepsy", (5, 30)), ("Depression", "depression", (20, 60)),
    ("Alzheimer disease", "alzheimers", (68, 88)), ("Pulmonary tuberculosis", "tb", (20, 60)), ("Rheumatoid arthritis", "ra", (30, 60)),
]

PATIENTS: list[dict] = []
RELATIONSHIPS: list[list] = []
ALLERGY_ROWS: list[list] = []
FAMILY_ROWS: list[list] = []


def _age_band_sample(rng):
    band = rng.choices(config.AGE_BANDS, weights=[b[2] for b in config.AGE_BANDS])[0]
    return rng.randint(band[0], band[1])


def _dob_from_age(rng, age: int) -> date:
    ref = config.REFERENCE_DATE
    latest = date(ref.year - age, ref.month, ref.day)
    d = latest - timedelta(days=rng.randint(0, 364))
    return min(d, ref - timedelta(days=1))


def _new_person(rng, age, gender, community, residence, household=None):
    return dict(age_ref=age, gender=gender, community=community, residence=residence, household=household,
                dob=_dob_from_age(rng, age), relations=[], links={})


def _make_households(rng, target_people: int):
    """Family households whose members are all registered patients."""
    people, households = [], 0
    while len(people) < target_people:
        households += 1
        hid = f"HH{households:05d}"
        res = _pick_residence(rng)
        comm = res[3] or weighted(rng, names.MAHARASHTRA_COMMUNITY)
        kind = rng.choices(["couple", "family", "three_gen", "parent_child"], weights=[0.25, 0.45, 0.15, 0.15])[0]
        members = []
        if kind in ("couple", "family", "three_gen"):
            h_age = rng.randint(24, 72) if kind != "three_gen" else rng.randint(30, 55)
            w_age = max(19, h_age - rng.randint(0, 7))
            h = _new_person(rng, h_age, "Male", comm, res, hid)
            w = _new_person(rng, w_age, "Female", comm, res, hid)
            members += [h, w]
            _link(h, w, "Wife", "Husband")
            if kind in ("family", "three_gen"):
                for _ in range(rng.choices([1, 2, 3], weights=[0.4, 0.45, 0.15])[0]):
                    gap = rng.randint(21, 38)
                    c_age = w_age - gap
                    if c_age < 0:
                        continue
                    c = _new_person(rng, c_age, rng.choice(["Male", "Female"]), comm, res, hid)
                    members.append(c)
                    _link(h, c, "Son" if c["gender"] == "Male" else "Daughter", "Father")
                    _link(w, c, "Son" if c["gender"] == "Male" else "Daughter", "Mother")
                    c["mother_ref"] = w
                    for o in members[2:-1]:
                        _link(o, c, "Brother" if c["gender"] == "Male" else "Sister", "Brother" if o["gender"] == "Male" else "Sister")
            if kind == "three_gen":
                g = _new_person(rng, min(98, h_age + rng.randint(24, 34)), rng.choice(["Male", "Female"]), comm, res, hid)
                members.append(g)
                _link(g, h, "Son", "Father" if g["gender"] == "Male" else "Mother")
                for c in members[2:-1]:
                    _link(g, c, "Grandson" if c["gender"] == "Male" else "Granddaughter", "Grandfather" if g["gender"] == "Male" else "Grandmother")
        else:
            p_age = rng.randint(58, 90)
            p = _new_person(rng, p_age, rng.choice(["Male", "Female"]), comm, res, hid)
            c = _new_person(rng, p_age - rng.randint(24, 36), rng.choice(["Male", "Female"]), comm, res, hid)
            members += [p, c]
            _link(p, c, "Son" if c["gender"] == "Male" else "Daughter", "Father" if p["gender"] == "Male" else "Mother")
        people += members
    people = people[:target_people]
    kept = {id(x) for x in people}
    for x in people:   # drop links to members cut off by the size limit
        x["relations"] = [(o, r) for o, r in x["relations"] if id(o) in kept]
        if x.get("mother_ref") is not None and id(x["mother_ref"]) not in kept:
            x["mother_ref"] = None
    return people


def _link(a, b, b_is_to_a, a_is_to_b):
    a["relations"].append((b, b_is_to_a))
    b["relations"].append((a, a_is_to_b))


def _pick_residence(rng):
    return rng.choices(names.RESIDENCES, weights=[r[4] for r in names.RESIDENCES])[0]


def _death_probability(age_ref: int) -> float:
    if age_ref < 1:
        return 0.004
    if age_ref < 13:
        return 0.005
    if age_ref < 20:
        return 0.008
    if age_ref < 40:
        return 0.016
    if age_ref < 60:
        return 0.06
    if age_ref < 80:
        return 0.17
    return 0.45


def _death_cause(rng, age_at_death: int) -> str:
    if age_at_death < 18:
        return rng.choices(["accident", "infection", "cancer"], weights=[0.35, 0.40, 0.25])[0]
    if age_at_death < 40:
        return rng.choices(["accident", "infection", "cancer", "cardiovascular", "kidney", "liver"], weights=[0.35, 0.22, 0.2, 0.1, 0.06, 0.07])[0]
    w = dict(config.DEATH_CAUSE_WEIGHTS)
    if age_at_death < 65:
        w["neuro_degenerative"] = 0.0
        w["accident"] = 0.08
    else:
        w["accident"] = 0.02
    return weighted(rng, w)


def build_patients() -> list[dict]:
    rng = rng_for("patients")
    fake = Faker("en_IN")
    fake.seed_instance(config.SEED + 1)
    n_house = int(config.TOTAL_PATIENTS * config.HOUSEHOLD_LINK_RATE)
    people = _make_households(rng, n_house)
    # independents
    while len(people) < config.TOTAL_PATIENTS:
        res = _pick_residence(rng)
        comm = res[3] or weighted(rng, names.MAHARASHTRA_COMMUNITY)
        g = weighted(rng, config.GENDER_WEIGHTS)
        people.append(_new_person(rng, _age_band_sample(rng), g, comm, res))
    # a few household members are recorded with gender "Other" only among independents (weights above)

    used_names = set()
    for p in people:
        pool = names.COMMUNITIES[p["community"]]
        g = p["gender"]
        first_pool = pool["m"] if g == "Male" else (pool["f"] if g == "Female" else pool["m"] + pool["f"])
        hh_last = None
        for o, rel in p["relations"]:
            if o.get("last") and rel in ("Husband", "Father", "Son", "Brother", "Sister", "Daughter", "Grandfather", "Grandmother", "Mother", "Wife"):
                hh_last = o["last"]
                break
        for _ in range(50):
            first = rng.choice(first_pool)
            last = hh_last or rng.choice(pool["last"])
            if p["community"] == "punjabi" and g == "Female" and not hh_last and rng.random() < 0.5:
                last = "Kaur"
            if (first, last, p["dob"].year) not in used_names:
                break
        used_names.add((first, last, p["dob"].year))
        p["first"], p["last"] = first, last
        p["preferred_language"] = weighted(rng, pool["language"])

    # mortality plan
    for p in people:
        p["death_date"] = None
        if rng.random() < _death_probability(p["age_ref"]):
            lo = max(config.HISTORY_START + timedelta(days=30), p["dob"] + timedelta(days=3))
            if p.get("mother_ref") is not None:
                pass
            # parents of hospital-born children must outlive the birth by a year (handled after birth flags)
            dd = rand_date(rng, lo, config.REFERENCE_DATE - timedelta(days=2))
            p["death_date"] = dd
            p["age_at_death"] = age_on(p["dob"], dd)
            p["death_cause"] = _death_cause(rng, p["age_at_death"])
            p["death_in_hospital"] = rng.random() < config.IN_HOSPITAL_DEATH_SHARE or p["death_cause"] in ("cancer", "kidney")
    # hospital births: a child born after 2006 whose mother is a patient is (usually) born here
    for p in people:
        m = p.get("mother_ref")
        p["born_here"] = False
        if m is not None and p["dob"] >= config.HISTORY_START + timedelta(days=270) and rng.random() < 0.8:
            mage = age_on(m["dob"], p["dob"])
            if 18 <= mage <= 44 and (m["death_date"] is None or m["death_date"] > p["dob"] + timedelta(days=400)) \
                    and (p["death_date"] is None or p["death_date"] > p["dob"] + timedelta(days=60)):
                p["born_here"] = True
                m.setdefault("deliveries", []).append(p)
        elif m is None and p["age_ref"] <= 1 and rng.random() < 0.6:
            p["born_here"] = True   # mother not a registered patient in this dataset

    # registration dates
    for p in people:
        end = p["death_date"] or config.REFERENCE_DATE
        lo = max(config.HISTORY_START, p["dob"])
        if p["born_here"]:
            reg = p["dob"]
        else:
            r = rng.random() ** (1.5 if p["death_date"] is None else 1.2)
            reg = lo + timedelta(days=int(r * max(0, (end - lo).days - 1)))
        for child in p.get("deliveries", []):
            reg = min(reg, max(lo, child["dob"] - timedelta(days=rng.randint(230, 270))))
        p["reg_date"] = min(reg, end)

    # profile
    for p in people:
        age = p["age_at_death"] if p["death_date"] else p["age_ref"]
        if p["death_date"]:
            c = p["death_cause"]
            prof = rng.choice(["one_time", "occasional"]) if c == "accident" else (
                rng.choice(["occasional", "regular"]) if c == "infection" else rng.choices(["regular", "chronic_multi", "complex"], weights=[0.15, 0.45, 0.4])[0])
        else:
            if age < 13:
                w = [0.25, 0.45, 0.22, 0.06, 0.02]
            elif age < 40:
                w = [0.25, 0.40, 0.24, 0.08, 0.03]
            elif age < 60:
                w = [0.15, 0.28, 0.30, 0.20, 0.07]
            else:
                w = [0.10, 0.20, 0.30, 0.30, 0.10]
            prof = rng.choices(list(config.PROFILE_WEIGHTS), weights=w)[0]
        p["rare"] = p["death_date"] is None and rng.random() < config.RARE_DISEASE_RATE
        if p["rare"]:
            prof = "complex"
        if p.get("deliveries") and prof == "one_time":
            prof = "occasional"
        p["profile"] = prof

    # lifestyle, anthropometry
    for p in people:
        male = p["gender"] == "Male"
        p["smoking"] = rng.choices(["Never", "Current", "Former"], weights=[0.62, 0.22, 0.16] if male else [0.96, 0.02, 0.02])[0]
        p["smoke_start_age"] = rng.randint(16, 26)
        p["smoke_quit_age"] = rng.randint(30, 60)
        p["tobacco_chewing"] = rng.random() < (0.15 if male else 0.04)
        p["alcohol"] = rng.choices(["None", "Occasional", "Regular"], weights=[0.5, 0.35, 0.15] if male else [0.88, 0.11, 0.01])[0]
        p["activity"] = rng.choices(["Sedentary", "Moderately active", "Active"], weights=[0.45, 0.4, 0.15])[0]
        veg_bias = 0.6 if p["community"] in ("gujarati", "marathi") else 0.3
        p["diet"] = rng.choices(["Vegetarian", "Non-vegetarian", "Eggetarian"], weights=[veg_bias, 1 - veg_bias - 0.1, 0.1])[0]
        p["height_cm"] = round(rng.gauss(168, 7) if male else rng.gauss(155, 6), 1)
        p["bmi_base"] = max(16.5, min(42, rng.gauss(24.8 if p["activity"] == "Sedentary" else 23.2, 3.8)))
        p["occupation_kind"] = "general"

    # demographics text fields
    for p in people:
        res = p["residence"]
        p["city"], p["state"] = res[0], res[1]
        p["postal_code"] = f"{res[2]}{rng.randint(1, 62):03d}" if res[2] in ("411", "400") else f"{res[2]}{rng.randint(1, 99):03d}"
        p["phone"] = f"+91 00{rng.randint(100, 999)} {rng.randint(10000, 99999)}"
        age = p["age_at_death"] if p["death_date"] else p["age_ref"]
        if age < 18:
            p["marital"] = "Not applicable (minor)"
        else:
            spouse = any(r in ("Wife", "Husband") for _, r in p["relations"])
            if spouse:
                p["marital"] = "Married"
            elif age < 26:
                p["marital"] = rng.choices(["Single", "Married"], weights=[0.75, 0.25])[0]
            elif age < 60:
                p["marital"] = rng.choices(["Married", "Single", "Divorced", "Widowed"], weights=[0.82, 0.1, 0.04, 0.04])[0]
            else:
                p["marital"] = rng.choices(["Married", "Widowed", "Single"], weights=[0.62, 0.35, 0.03])[0]
        if age < 5:
            p["occupation"] = "Not applicable (child)"
        elif age < 18:
            p["occupation"] = "Student (school)"
        elif age < 23 and rng.random() < 0.6:
            p["occupation"] = "Student (college)"
        elif age >= 62 and rng.random() < 0.75:
            p["occupation"] = "Retired"
        else:
            occ = rng.choices(OCCUPATIONS, weights=[o[1] * (0.3 if (o[0] == "Homemaker" and p["gender"] == "Male") else 1) for o in OCCUPATIONS])[0]
            p["occupation"], p["occupation_kind"] = occ[0], occ[2]
        first_ascii = p["first"].lower().replace("'", "")
        last_ascii = p["last"].lower().replace("'", "").replace(" ", "")
        p["email"] = (f"{first_ascii}.{last_ascii}{rng.randint(1, 999)}@example.com" if age >= 16
                      else f"{last_ascii}.family{rng.randint(1, 999)}@example.net")

    # insurance (family floater shared within a household)
    hh_ins = {}
    for p in people:
        key = p["household"] or id(p)
        if key not in hh_ins:
            kind = rng.choices(["self", "private", "govt"], weights=[0.35, 0.5, 0.15])[0]
            if kind == "self":
                hh_ins[key] = (SELF_PAY, "")
            else:
                prov = GOVT_SCHEME if kind == "govt" else rng.choice(INSURERS)
                prefix = "".join(w[0] for w in prov.split()[:3]).upper()
                hh_ins[key] = (prov, f"{prefix}-{fake.bothify('####-######')}")
        p["insurance_provider"], p["policy_id"] = hh_ins[key]

    # allergies
    for p in people:
        p["allergies"] = []
        if rng.random() < 0.22:
            for _ in range(rng.choices([1, 2], weights=[0.85, 0.15])[0]):
                a = rng.choice(ALLERGENS)
                if any(x["allergen"] == a[0] for x in p["allergies"]):
                    continue
                end = p["death_date"] or config.REFERENCE_DATE
                lo = p["dob"] + timedelta(days=180 if a[1] == "Food" else 365)
                if lo >= end:
                    continue
                d = rand_date(rng, lo, end)
                reaction = rng.choice(a[2])
                sev = "Severe" if "Anaphylaxis" in reaction else rng.choice(["Mild", "Moderate"])
                status = "Active"
                if a[0] in ("Cow's milk protein", "Egg") and age_on(p["dob"], d) < 3 and rng.random() < 0.7:
                    status = "Resolved (outgrown)"
                p["allergies"].append(dict(allergen=a[0], type=a[1], reaction=reaction, severity=sev, date=d, status=status, drug_class=a[3]))

    # family history (base, before linking registered relatives)
    for p in people:
        p["family"] = []
        k = rng.choices([0, 1, 2, 3], weights=[0.35, 0.35, 0.2, 0.1])[0]
        for _ in range(k):
            cond = rng.choice(FAMILY_CONDITIONS)
            rel = rng.choice(["Father", "Mother", "Brother", "Sister", "Paternal grandfather", "Paternal grandmother", "Maternal grandfather", "Maternal grandmother"])
            if cond[0] == "Breast cancer" and rel in ("Father", "Brother", "Paternal grandfather", "Maternal grandfather"):
                rel = "Mother"
            if cond[0] == "Prostate cancer" and rel in ("Mother", "Sister", "Paternal grandmother", "Maternal grandmother"):
                rel = "Father"
            age_dx = rng.randint(*cond[2])
            if rel in ("Brother", "Sister"):
                age_dx = min(age_dx, max(5, (p["age_ref"] or 1) + rng.randint(-5, 5)))
            note = rng.choice(["On treatment", "Reported by patient", "Controlled on medication", "Deceased" if age_dx > 55 and "grand" in rel else "Reported by patient"])
            p["family"].append(dict(relationship=rel, condition=cond[0], key=cond[1], age=age_dx, notes=note))
        p["family_keys"] = {f["key"] for f in p["family"]}

    # ID assignment in order of registration (as a real HIMS would issue them)
    people.sort(key=lambda x: (x["reg_date"], x["dob"]))
    for i, p in enumerate(people, 1):
        p["user_id"] = f"PAT{i:06d}"
    # emergency contacts
    for p in people:
        alive_rel = [(o, r) for o, r in p["relations"] if o["death_date"] is None or (p["death_date"] and o["death_date"] > p["death_date"])]
        adult_rel = [(o, r) for o, r in alive_rel if (o["age_ref"] or 0) >= 18]
        if adult_rel:
            o, r = rng.choice(adult_rel)
            p["emergency_contact"] = f"{o['first']} {o['last']} ({r}) - {o['phone']} [{o['user_id']}]"
        else:
            pool = names.COMMUNITIES[p["community"]]
            age = p["age_at_death"] if p["death_date"] else p["age_ref"]
            rel = rng.choice(["Mother", "Father"]) if age < 18 else rng.choice(["Spouse", "Brother", "Sister", "Son", "Daughter", "Friend"])
            gender_f = rel in ("Mother", "Sister", "Daughter") or (rel in ("Spouse",) and p["gender"] == "Male")
            nm = f"{rng.choice(pool['f'] if gender_f else pool['m'])} {p['last'] if rel != 'Friend' else rng.choice(pool['last'])}"
            p["emergency_contact"] = f"{nm} ({rel}) - +91 00{rng.randint(100, 999)} {rng.randint(10000, 99999)}"
    PATIENTS.extend(people)
    return PATIENTS


def finalize(doctors_by_id: dict) -> None:
    """Called after the medical simulation: statuses, primary doctor, relationship & family-history rows."""
    rng = rng_for("patients:finalize")
    for p in PATIENTS:
        if p["death_date"]:
            p["status"] = "Deceased"
        elif p.get("last_visit") and (config.REFERENCE_DATE - p["last_visit"]).days > 3 * 365:
            p["status"] = "Inactive"
        else:
            p["status"] = "Active"
    # relationships (both directions)
    n = 0
    for p in PATIENTS:
        for o, rel in p["relations"]:
            n += 1
            RELATIONSHIPS.append([f"REL{n:06d}", p["user_id"], o["user_id"], rel, p["household"],
                                  f"{o['first']} {o['last']} is the patient's {rel.lower()}; same household ({p['household']})."])
    # allergies
    n = 0
    for p in PATIENTS:
        for a in p["allergies"]:
            n += 1
            ALLERGY_ROWS.append([f"ALG{n:06d}", p["user_id"], a["allergen"], a["type"], a["reaction"], a["severity"], a["date"].isoformat(), a["status"]])
    # family history: base + registered relatives' real chronic diagnoses
    n = 0
    for p in PATIENTS:
        rows = list(p["family"])
        for o, rel in p["relations"]:
            if rel in ("Father", "Mother", "Brother", "Sister", "Son", "Daughter", "Grandfather", "Grandmother", "Husband", "Wife"):
                if rel in ("Husband", "Wife"):
                    continue  # spouses are not blood relatives
                for key, (name, onset) in (o.get("chronic_dx") or {}).items():
                    rows.append(dict(relationship=rel, condition=name, age=age_on(o["dob"], onset), onset=onset.isoformat(),
                                     notes=f"Relative is a registered patient ({o['user_id']}); documented in hospital records"))
        for f in rows:
            n += 1
            FAMILY_ROWS.append([f"FH{n:06d}", p["user_id"], f["relationship"], f["condition"], f["age"], f["notes"]])
        p["family_rows"] = rows


def write():
    cols = ["user_id", "first_name", "last_name", "age", "date_of_birth", "gender", "blood_group", "phone_number", "email", "city", "state",
            "postal_code", "marital_status", "occupation", "emergency_contact", "registration_date", "patient_status", "deceased_date",
            "primary_doctor_id", "insurance_provider", "insurance_policy_id", "preferred_language", "household_id"]
    rows = []
    for p in PATIENTS:
        age = p["age_at_death"] if p["death_date"] else age_on(p["dob"], config.REFERENCE_DATE)
        rows.append([p["user_id"], p["first"], p["last"], age, p["dob"].isoformat(), p["gender"], p["blood_group"], p["phone"], p["email"],
                     p["city"], p["state"], p["postal_code"], p["marital"], p["occupation"], p["emergency_contact"], p["reg_date"].isoformat(),
                     p["status"], p["death_date"].isoformat() if p["death_date"] else "", p["primary_doctor_id"], p["insurance_provider"],
                     p["policy_id"], p["preferred_language"], p["household"] or ""])
    write_csv(rows, cols, "patient_index.csv")
    write_csv(RELATIONSHIPS, ["relationship_id", "user_id", "related_user_id", "relationship", "household_id", "notes"], "patient_relationships.csv")
    write_csv(ALLERGY_ROWS, ["allergy_id", "user_id", "allergen", "allergy_type", "reaction", "severity", "diagnosis_date", "current_status"], "patient_allergies.csv")
    write_csv(FAMILY_ROWS, ["family_history_id", "user_id", "relationship", "condition", "age_at_diagnosis", "notes"], "family_history.csv")


def assign_blood_groups():
    """ABO/Rh with Mendelian inheritance when both parents are registered patients."""
    rng = rng_for("blood")
    geno_options = {"A": [("A", "A"), ("A", "O"), ("A", "O")], "B": [("B", "B"), ("B", "O"), ("B", "O")], "AB": [("A", "B")], "O": [("O", "O")]}
    rh_options = {"+": [("+", "+"), ("+", "-"), ("+", "-")], "-": [("-", "-")]}

    def phenotype(g, rh):
        s = set(g)
        abo = "AB" if s == {"A", "B"} else ("A" if "A" in s else ("B" if "B" in s else "O"))
        return abo + ("+" if "+" in rh else "-")

    for p in sorted(PATIENTS, key=lambda x: x["dob"]):
        father = next((o for o, r in p["relations"] if r == "Father"), None)
        mother = next((o for o, r in p["relations"] if r == "Mother"), None)
        if father and mother and "abo_geno" in father and "abo_geno" in mother:
            g = (rng.choice(father["abo_geno"]), rng.choice(mother["abo_geno"]))
            rh = (rng.choice(father["rh_geno"]), rng.choice(mother["rh_geno"]))
        else:
            bg = weighted(rng, config.BLOOD_GROUP_WEIGHTS)
            g = rng.choice(geno_options[bg[:-1]])
            rh = rng.choice(rh_options[bg[-1]])
        p["abo_geno"], p["rh_geno"] = g, rh
        p["blood_group"] = phenotype(g, rh)
