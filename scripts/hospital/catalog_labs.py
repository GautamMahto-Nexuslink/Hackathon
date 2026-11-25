"""Laboratory test catalog and state-driven result generator.

Results are computed from the patient's clinical state at the time of the test
(e.g. a latent HbA1c trajectory for diabetics, an eGFR trajectory for CKD,
TSH that normalises on treatment, platelets that fall in dengue). Reference
ranges are age/sex specific. Values are SIMULATED and simplified for testing a
retrieval chatbot - they are not clinical reference data.
"""
from __future__ import annotations

import random

TESTS = {
    "CBC": ("Complete Blood Count", ["Haemoglobin", "Total WBC count", "Neutrophils", "Lymphocytes", "Platelet count", "MCV", "Haematocrit"]),
    "FBS": ("Blood Sugar (Fasting & Post-prandial)", ["Fasting blood glucose", "Post-prandial blood glucose"]),
    "HBA1C": ("Glycated Haemoglobin (HbA1c)", ["HbA1c"]),
    "LIPID": ("Lipid Profile", ["Total cholesterol", "LDL cholesterol", "HDL cholesterol", "Triglycerides"]),
    "LFT": ("Liver Function Test", ["Total bilirubin", "Direct bilirubin", "ALT (SGPT)", "AST (SGOT)", "Alkaline phosphatase", "Serum albumin"]),
    "KFT": ("Kidney Function Test", ["Blood urea", "Serum creatinine", "eGFR", "Serum uric acid"]),
    "ELEC": ("Serum Electrolytes", ["Sodium", "Potassium", "Chloride", "Bicarbonate"]),
    "TFT": ("Thyroid Function Test", ["TSH", "Free T4", "Free T3"]),
    "URINE": ("Urine Routine & Microscopy", ["Urine pH", "Specific gravity", "Urine protein", "Urine glucose", "Pus cells", "Urine nitrite"]),
    "UACR": ("Urine Albumin-Creatinine Ratio", ["Urine albumin-creatinine ratio"]),
    "VITD": ("Vitamin D (25-OH)", ["25-hydroxy vitamin D"]),
    "B12": ("Vitamin B12", ["Vitamin B12"]),
    "CRP": ("C-Reactive Protein", ["CRP"]),
    "ESR": ("Erythrocyte Sedimentation Rate", ["ESR"]),
    "TROP": ("Cardiac Troponin I", ["Troponin I", "CK-MB"]),
    "BNP": ("NT-proBNP", ["NT-proBNP"]),
    "DENGUE": ("Dengue Serology", ["Dengue NS1 antigen", "Dengue IgM antibody"]),
    "MP": ("Malaria Parasite (Smear & Rapid Antigen)", ["Peripheral smear for malaria parasite", "Malaria rapid antigen"]),
    "WIDAL": ("Widal Test", ["S. Typhi O titre", "S. Typhi H titre"]),
    "COVID": ("SARS-CoV-2 RT-PCR", ["SARS-CoV-2 RNA", "Ct value"]),
    "AFB": ("Sputum AFB & CBNAAT", ["Sputum AFB smear", "CBNAAT MTB", "Rifampicin resistance"]),
    "BCULT": ("Blood Culture & Sensitivity", ["Blood culture"]),
    "UCULT": ("Urine Culture & Sensitivity", ["Urine culture"]),
    "HBSAG": ("Hepatitis B Surface Antigen", ["HBsAg"]),
    "PTINR": ("Prothrombin Time / INR", ["Prothrombin time", "INR"]),
    "APTT": ("Activated Partial Thromboplastin Time", ["APTT"]),
    "LIPASE": ("Serum Lipase", ["Serum lipase"]),
    "LACTATE": ("Serum Lactate", ["Serum lactate"]),
    "RAF": ("Rheumatoid Factor", ["Rheumatoid factor"]),
    "CALCIUM": ("Serum Calcium", ["Serum calcium"]),
    "PSA": ("Prostate Specific Antigen", ["Total PSA"]),
    "CEA": ("Carcinoembryonic Antigen", ["CEA"]),
    "PBS": ("Peripheral Blood Smear", ["Peripheral smear"]),
    "OGTT": ("Oral Glucose Tolerance Test (75 g, pregnancy)", ["OGTT fasting", "OGTT 1 hour", "OGTT 2 hour"]),
    "BILI_NEO": ("Neonatal Serum Bilirubin", ["Total serum bilirubin (neonatal)"]),
    "ALBUMIN": ("Serum Albumin", ["Serum albumin"]),
    "FERRITIN": ("Serum Ferritin", ["Serum ferritin"]),
    "ANA": ("Antinuclear Antibody (IIF)", ["ANA"]),
    "CERULO": ("Serum Ceruloplasmin", ["Serum ceruloplasmin"]),
    "WBCT": ("20-minute Whole Blood Clotting Test", ["20WBCT"]),
}

# Approximate list prices (INR, at reference-date levels) used by billing
TEST_PRICE = {
    "CBC": 350, "FBS": 200, "HBA1C": 550, "LIPID": 650, "LFT": 700, "KFT": 650, "ELEC": 550, "TFT": 750, "URINE": 200,
    "UACR": 600, "VITD": 1400, "B12": 1100, "CRP": 500, "ESR": 150, "TROP": 1200, "BNP": 2200, "DENGUE": 1300, "MP": 400,
    "WIDAL": 300, "COVID": 800, "AFB": 1500, "BCULT": 1400, "UCULT": 800, "HBSAG": 450, "PTINR": 450, "APTT": 550,
    "LIPASE": 800, "LACTATE": 700, "RAF": 600, "CALCIUM": 300, "PSA": 900, "CEA": 1100, "PBS": 300, "OGTT": 450,
    "BILI_NEO": 350, "ALBUMIN": 250, "FERRITIN": 900, "ANA": 1300, "CERULO": 1600, "WBCT": 100,
}


def _r(rng, lo, hi, dp=1):
    v = round(rng.uniform(lo, hi), dp)
    return int(v) if dp == 0 else v


def _normal(rng, lo, hi, dp=1, edge=0.06):
    """Mostly mid-range, occasionally drifts just outside (natural borderline values)."""
    span = hi - lo
    if rng.random() < edge:
        v = rng.choice([lo - span * rng.uniform(0.01, 0.08), hi + span * rng.uniform(0.01, 0.08)])
    else:
        v = rng.uniform(lo + span * 0.1, hi - span * 0.1)
    v = round(v, dp)
    return int(v) if dp == 0 else v


def _flag(v, lo, hi, crit_lo=None, crit_hi=None):
    if crit_lo is not None and v < crit_lo:
        return "LL", "Critical low"
    if crit_hi is not None and v > crit_hi:
        return "HH", "Critical high"
    if lo is not None and v < lo:
        return "L", "Low"
    if hi is not None and v > hi:
        return "H", "High"
    return "N", "Normal"


def generate(code: str, ctx: dict, rng: random.Random) -> list[tuple]:
    """Return rows of (parameter, value, unit, reference_range, flag, interpretation)."""
    sex, age = ctx["sex"], ctx["age"]
    female = sex == "Female"
    s = ctx  # state signals
    out: list[tuple] = []

    def num(param, v, unit, lo, hi, ref, crit_lo=None, crit_hi=None, interp=None, flag=None):
        f, i = _flag(v, lo, hi, crit_lo, crit_hi)
        out.append((param, v, unit, ref, flag or f, interp or i))

    def qual(param, value, ref, abnormal, interp_abn="Abnormal", interp_norm="Normal"):
        out.append((param, value, "", ref, "A" if abnormal else "N", interp_abn if abnormal else interp_norm))

    if code == "CBC":
        if age < 0.08:
            hb_lo, hb_hi = 14.0, 22.0
        elif age < 1:
            hb_lo, hb_hi = 10.5, 13.5
        elif age < 12:
            hb_lo, hb_hi = 11.0, 14.5
        elif female:
            hb_lo, hb_hi = (11.0, 14.0) if s.get("pregnant") else (12.0, 15.5)
        else:
            hb_lo, hb_hi = 13.0, 17.0
        hb = s.get("hb") or _normal(rng, hb_lo, hb_hi)
        if s.get("infection") in ("malaria_v", "malaria_f"):
            hb = min(hb, _r(rng, hb_lo - 2.5, hb_lo + 0.5))
        num("Haemoglobin", round(hb, 1), "g/dL", hb_lo, hb_hi, f"{hb_lo}-{hb_hi}", crit_lo=7.0)
        wlo, whi = (9.0, 30.0) if age < 0.08 else ((5.0, 15.0) if age < 12 else (4.0, 11.0))
        inf = s.get("infection")
        if inf in ("bacterial", "uti_severe", "sepsis") or s.get("appendicitis"):
            wbc = _r(rng, whi + 1, whi + 12)
        elif inf in ("dengue",):
            wbc = _r(rng, 1.8, 3.9)
        elif inf == "covid":
            wbc = _r(rng, 3.2, 9.5)
        elif s.get("leukemia"):
            wbc = rng.choice([_r(rng, 35, 120), _r(rng, 1.0, 2.5)])
        else:
            wbc = _normal(rng, wlo, whi)
        num("Total WBC count", wbc, "x10^3/µL", wlo, whi, f"{wlo}-{whi}", crit_lo=1.0, crit_hi=50.0)
        neut = _r(rng, 78, 90, 0) if inf in ("bacterial", "sepsis") or s.get("appendicitis") else _normal(rng, 40, 75, 0)
        lym = _r(rng, 8, 18, 0) if inf == "covid" else max(5, min(55, round(100 - neut - rng.uniform(5, 12))))
        num("Neutrophils", neut, "%", 40, 75, "40-75")
        num("Lymphocytes", lym, "%", 20, 45, "20-45")
        if inf == "dengue":
            plt = s.get("platelets") or _r(rng, 22, 95, 0)
        elif inf == "malaria_f":
            plt = _r(rng, 45, 130, 0)
        elif s.get("leukemia"):
            plt = _r(rng, 12, 70, 0)
        else:
            plt = _normal(rng, 150, 410, 0)
        num("Platelet count", plt, "x10^3/µL", 150, 410, "150-410", crit_lo=20)
        mlo, mhi = (75, 95) if age < 12 else (80, 100)
        mcv = _r(rng, 62, 76, 0) if s.get("iron_low") or s.get("thal") else (_r(rng, 102, 118, 0) if s.get("b12_low") else _normal(rng, mlo, mhi, 0))
        num("MCV", mcv, "fL", mlo, mhi, f"{mlo}-{mhi}")
        num("Haematocrit", round(hb * rng.uniform(2.9, 3.1), 1), "%", round(hb_lo * 3, 0), round(hb_hi * 3, 0), f"{round(hb_lo*3)}-{round(hb_hi*3)}")

    elif code == "FBS":
        a1c = s.get("hba1c")
        if a1c:
            fbs = round(max(65, 28.7 * a1c - 46.7 - rng.uniform(5, 30)))
            pp = round(fbs + rng.uniform(40, 90))
        else:
            fbs, pp = round(_normal(rng, 72, 99, 0)), round(_normal(rng, 90, 139, 0))
        f, i = _flag(fbs, 70, 99, 54, 400)
        if f == "H" and fbs < 126:
            f, i = "B", "Borderline - impaired fasting glucose"
        out.append(("Fasting blood glucose", fbs, "mg/dL", "70-99", f, i))
        num("Post-prandial blood glucose", pp, "mg/dL", 70, 139, "70-139", crit_hi=450)

    elif code == "HBA1C":
        v = round(s.get("hba1c") or _normal(rng, 4.6, 5.6, 1, edge=0.08), 1)
        if v < 5.7:
            f, i = "N", "Normal"
        elif v < 6.5:
            f, i = "B", "Borderline - prediabetes range"
        elif v < 7.0:
            f, i = "H", "Diabetic range - at target (< 7%)"
        elif v < 9.0:
            f, i = "H", "High - above diabetic target"
        else:
            f, i = "HH", "Very high - poor glycaemic control"
        out.append(("HbA1c", v, "%", "4.0-5.6", f, i))

    elif code == "LIPID":
        ldl = s.get("ldl") or _normal(rng, 70, 125, 0, edge=0.15)
        hdl = round(_r(rng, 32, 48, 0) if s.get("metabolic") else _r(rng, 40, 65, 0))
        tg = round(_r(rng, 160, 320, 0) if s.get("metabolic") else _normal(rng, 70, 145, 0, edge=0.15))
        tc = round(ldl + hdl + tg / 5)
        f, i = ("H", "High") if tc >= 240 else (("B", "Borderline high") if tc >= 200 else ("N", "Desirable"))
        out.append(("Total cholesterol", tc, "mg/dL", "< 200", f, i))
        ldl = round(ldl)
        f, i = ("H", "High") if ldl >= 160 else (("B", "Borderline high") if ldl >= 130 else ("N", "Optimal / near optimal"))
        out.append(("LDL cholesterol", ldl, "mg/dL", "< 100 (optimal)", f, i))
        hlo = 50 if female else 40
        out.append(("HDL cholesterol", hdl, "mg/dL", f"> {hlo}", "L" if hdl < hlo else "N", "Low" if hdl < hlo else "Normal"))
        f, i = ("H", "High") if tg >= 200 else (("B", "Borderline high") if tg >= 150 else ("N", "Normal"))
        out.append(("Triglycerides", tg, "mg/dL", "< 150", f, i))

    elif code == "LFT":
        liver = s.get("liver")
        if liver == "hepatitis":
            tb, db, alt, ast, alp = _r(rng, 2.5, 9), None, _r(rng, 400, 1800, 0), _r(rng, 300, 1400, 0), _r(rng, 150, 320, 0)
        elif liver == "chronic_hbv":
            tb, db, alt, ast, alp = _r(rng, 0.5, 1.6), None, _r(rng, 45, 140, 0), _r(rng, 38, 110, 0), _normal(rng, 50, 140, 0)
        elif liver == "fatty":
            tb, db, alt, ast, alp = _normal(rng, 0.3, 1.1), None, _r(rng, 48, 110, 0), _r(rng, 35, 80, 0), _normal(rng, 50, 140, 0)
        elif liver == "cirrhosis":
            tb, db, alt, ast, alp = _r(rng, 1.8, 6), None, _r(rng, 30, 90, 0), _r(rng, 60, 160, 0), _r(rng, 140, 260, 0)
        elif liver == "obstructive":
            tb, db, alt, ast, alp = _r(rng, 1.4, 4.5), None, _r(rng, 60, 180, 0), _r(rng, 50, 150, 0), _r(rng, 180, 420, 0)
        elif liver == "mild":
            tb, db, alt, ast, alp = _r(rng, 0.8, 2.2), None, _r(rng, 50, 120, 0), _r(rng, 45, 110, 0), _normal(rng, 50, 140, 0)
        else:
            tb, db, alt, ast, alp = _normal(rng, 0.3, 1.1), None, _normal(rng, 10, 50, 0), _normal(rng, 12, 38, 0), _normal(rng, 50, 140, 0)
        db = round(tb * rng.uniform(0.15, 0.25) if tb <= 1.2 else tb * rng.uniform(0.45, 0.7), 1)
        alb = _r(rng, 2.4, 3.3) if liver == "cirrhosis" else _normal(rng, 3.6, 4.9)
        num("Total bilirubin", tb, "mg/dL", 0.2, 1.2, "0.2-1.2", crit_hi=15)
        num("Direct bilirubin", db, "mg/dL", 0.0, 0.3, "0.0-0.3")
        num("ALT (SGPT)", alt, "U/L", 7, 56, "7-56", crit_hi=1000)
        num("AST (SGOT)", ast, "U/L", 10, 40, "10-40", crit_hi=1000)
        num("Alkaline phosphatase", alp, "U/L", 44, 147, "44-147")
        num("Serum albumin", alb, "g/dL", 3.5, 5.0, "3.5-5.0")

    elif code == "KFT":
        egfr = s.get("egfr")
        if egfr is None:
            egfr = _r(rng, 92, 125, 0) if age < 50 else _r(rng, 70, 98, 0)
        egfr = max(4, round(egfr))
        base = 0.95 if not female else 0.75
        if age < 12:
            base = 0.45
        cr = round(base * (95 / max(egfr, 5)) ** 0.9, 2)
        urea = round(min(260, 12 + 22 * cr + rng.uniform(-4, 6)))
        clo, chi = (0.3, 0.7) if age < 12 else ((0.6, 1.1) if female else (0.7, 1.3))
        num("Blood urea", urea, "mg/dL", 15, 40, "15-40", crit_hi=200)
        num("Serum creatinine", cr, "mg/dL", clo, chi, f"{clo}-{chi}", crit_hi=7.0)
        if egfr >= 90:
            f, i = "N", "Normal kidney function"
        elif egfr >= 60:
            f, i = "B", "Mildly decreased (G2)"
        elif egfr >= 45:
            f, i = "L", "Moderately decreased (G3a)"
        elif egfr >= 30:
            f, i = "L", "Moderately to severely decreased (G3b)"
        elif egfr >= 15:
            f, i = "L", "Severely decreased (G4)"
        else:
            f, i = "LL", "Kidney failure (G5)"
        out.append(("eGFR", egfr, "mL/min/1.73m²", "≥ 90", f, i))
        ulo, uhi = (2.4, 6.0) if female else (3.4, 7.0)
        num("Serum uric acid", _r(rng, uhi, uhi + 2.5) if egfr < 45 else _normal(rng, ulo, uhi), "mg/dL", ulo, uhi, f"{ulo}-{uhi}")

    elif code == "ELEC":
        egfr = s.get("egfr") or 95
        k = _r(rng, 5.2, 6.4) if egfr < 20 else (_r(rng, 4.6, 5.6) if egfr < 35 else _normal(rng, 3.6, 5.0))
        if s.get("dehydrated"):
            na = _r(rng, 128, 136, 0)
        else:
            na = _normal(rng, 136, 144, 0)
        num("Sodium", na, "mmol/L", 135, 145, "135-145", crit_lo=125, crit_hi=155)
        num("Potassium", k, "mmol/L", 3.5, 5.1, "3.5-5.1", crit_lo=2.8, crit_hi=6.0)
        num("Chloride", _normal(rng, 99, 106, 0), "mmol/L", 98, 107, "98-107")
        num("Bicarbonate", _r(rng, 15, 21, 0) if egfr < 20 or s.get("infection") == "sepsis" else _normal(rng, 22, 29, 0), "mmol/L", 22, 29, "22-29")

    elif code == "TFT":
        t = s.get("thyroid")
        if t == "hypo_untreated":
            tsh, ft4, ft3 = _r(rng, 8, 28), _r(rng, 0.4, 0.8), _r(rng, 1.6, 2.6)
        elif t == "hypo_treated":
            tsh = _r(rng, 0.8, 4.2) if rng.random() < 0.8 else _r(rng, 4.6, 8.5)
            ft4, ft3 = _normal(rng, 0.9, 1.6), _normal(rng, 2.4, 4.0)
        elif t == "hyper_untreated":
            tsh, ft4, ft3 = _r(rng, 0.01, 0.08, 2), _r(rng, 2.2, 4.5), _r(rng, 5.0, 9.5)
        elif t == "hyper_treated":
            tsh, ft4, ft3 = _r(rng, 0.3, 3.5), _normal(rng, 0.9, 1.7), _normal(rng, 2.5, 4.0)
        else:
            tsh, ft4, ft3 = _normal(rng, 0.6, 4.2, edge=0.08), _normal(rng, 0.9, 1.7), _normal(rng, 2.4, 4.0)
        num("TSH", tsh, "µIU/mL", 0.4, 4.5, "0.4-4.5")
        num("Free T4", ft4, "ng/dL", 0.8, 1.8, "0.8-1.8")
        num("Free T3", ft3, "pg/mL", 2.3, 4.2, "2.3-4.2")

    elif code == "URINE":
        uti = s.get("infection") in ("uti", "uti_severe")
        out.append(("Urine pH", _r(rng, 5.0, 7.0), "", "4.5-8.0", "N", "Normal"))
        out.append(("Specific gravity", round(rng.uniform(1.008, 1.025), 3), "", "1.005-1.030", "N", "Normal"))
        prot = "2+" if (s.get("egfr") or 99) < 45 or s.get("preeclampsia") else ("Trace" if (s.get("egfr") or 99) < 60 else "Nil")
        qual("Urine protein", prot, "Nil", prot not in ("Nil",), "Proteinuria present", "Normal")
        a1c = s.get("hba1c") or 5
        glu = "2+" if a1c > 9.5 else ("1+" if a1c > 8.5 else "Nil")
        qual("Urine glucose", glu, "Nil", glu != "Nil", "Glycosuria present", "Normal")
        pus = f"{rng.randint(25, 60)}-{rng.randint(61, 100)}" if uti else f"{rng.randint(0, 2)}-{rng.randint(3, 4)}"
        qual("Pus cells", pus + " /hpf", "0-5 /hpf", uti, "Pyuria - suggests urinary infection", "Normal")
        qual("Urine nitrite", "Positive" if uti and rng.random() < 0.7 else "Negative", "Negative", uti and rng.random() < 0.7, "Positive - bacteriuria", "Normal")

    elif code == "UACR":
        egfr = s.get("egfr") or 95
        v = _r(rng, 320, 1400, 0) if egfr < 30 else (_r(rng, 40, 290, 0) if egfr < 60 or s.get("diabetic_renal") else _normal(rng, 5, 25, 0))
        f, i = ("H", "Severely increased albuminuria (A3)") if v > 300 else (("H", "Moderately increased albuminuria (A2)") if v >= 30 else ("N", "Normal"))
        out.append(("Urine albumin-creatinine ratio", v, "mg/g", "< 30", f, i))

    elif code == "VITD":
        v = _r(rng, 6, 19, 1) if s.get("vitd_low") else _normal(rng, 18, 48, 1, edge=0.2)
        f, i = ("L", "Deficient") if v < 20 else (("B", "Insufficient") if v < 30 else ("N", "Sufficient"))
        out.append(("25-hydroxy vitamin D", v, "ng/mL", "30-100", f, i))

    elif code == "B12":
        v = _r(rng, 95, 190, 0) if s.get("b12_low") else _normal(rng, 230, 780, 0, edge=0.1)
        f, i = ("L", "Deficient") if v < 200 else (("B", "Borderline low") if v < 300 else ("N", "Normal"))
        out.append(("Vitamin B12", v, "pg/mL", "200-900", f, i))

    elif code == "CRP":
        inf = s.get("infection")
        v = _r(rng, 40, 220) if inf in ("bacterial", "sepsis") or s.get("appendicitis") or s.get("pancreatitis") else (
            _r(rng, 8, 60) if inf in ("covid", "viral", "dengue", "typhoid", "malaria_v", "malaria_f", "inflammatory") else _normal(rng, 0.5, 4.5))
        num("CRP", v, "mg/L", 0, 5, "< 5", crit_hi=200)

    elif code == "ESR":
        hi = 20 if female else 15
        v = _r(rng, 35, 95, 0) if s.get("infection") in ("tb",) or s.get("inflammatory") else _normal(rng, 3, hi, 0)
        num("ESR", v, "mm/hr", 0, hi, f"0-{hi}")

    elif code == "TROP":
        if s.get("mi"):
            num("Troponin I", _r(rng, 1.8, 35, 2), "ng/mL", 0, 0.04, "0.00-0.04", crit_hi=0.5)
            num("CK-MB", _r(rng, 45, 210, 0), "U/L", 0, 25, "0-25")
        else:
            num("Troponin I", _r(rng, 0.0, 0.03, 2), "ng/mL", 0, 0.04, "0.00-0.04")
            num("CK-MB", _normal(rng, 5, 22, 0), "U/L", 0, 25, "0-25")

    elif code == "BNP":
        cut = 450 if age >= 75 else 125
        v = _r(rng, 900, 9500, 0) if s.get("hf") else _normal(rng, 20, cut * 0.9, 0)
        num("NT-proBNP", v, "pg/mL", 0, cut, f"< {cut}")

    elif code == "DENGUE":
        pos = s.get("infection") == "dengue"
        qual("Dengue NS1 antigen", "Positive" if pos else "Negative", "Negative", pos, "Positive - acute dengue infection")
        igm = pos and rng.random() < 0.55
        qual("Dengue IgM antibody", "Positive" if igm else "Negative", "Negative", igm, "Positive - recent dengue infection")

    elif code == "MP":
        inf = s.get("infection")
        if inf == "malaria_v":
            qual("Peripheral smear for malaria parasite", "Plasmodium vivax trophozoites seen", "No parasites seen", True, "Positive - P. vivax")
            qual("Malaria rapid antigen", "P. vivax (pLDH) positive", "Negative", True, "Positive - P. vivax")
        elif inf == "malaria_f":
            qual("Peripheral smear for malaria parasite", f"Plasmodium falciparum ring forms seen (parasitaemia {rng.choice([1, 2, 3, 4])}%)", "No parasites seen", True, "Positive - P. falciparum")
            qual("Malaria rapid antigen", "P. falciparum (HRP-2) positive", "Negative", True, "Positive - P. falciparum")
        else:
            qual("Peripheral smear for malaria parasite", "No parasites seen", "No parasites seen", False)
            qual("Malaria rapid antigen", "Negative", "Negative", False)

    elif code == "WIDAL":
        pos = s.get("infection") == "typhoid"
        o = rng.choice(["1:160", "1:320"]) if pos else rng.choice(["< 1:20", "1:20", "1:40"])
        h = rng.choice(["1:160", "1:320", "1:640"]) if pos else rng.choice(["< 1:20", "1:20", "1:40"])
        qual("S. Typhi O titre", o, "< 1:80", pos, "Significant titre")
        qual("S. Typhi H titre", h, "< 1:80", pos, "Significant titre")

    elif code == "COVID":
        pos = s.get("infection") == "covid"
        qual("SARS-CoV-2 RNA", "Detected" if pos else "Not detected", "Not detected", pos, "Positive - COVID-19")
        out.append(("Ct value", _r(rng, 16, 31) if pos else "Not applicable", "cycles", "Not applicable", "N", "Lower Ct = higher viral load" if pos else "Not applicable"))

    elif code == "AFB":
        pos = s.get("infection") == "tb" and not s.get("tb_treated")
        qual("Sputum AFB smear", rng.choice(["Positive (1+)", "Positive (2+)", "Positive (3+)"]) if pos else "Negative", "Negative", pos, "Acid-fast bacilli seen")
        qual("CBNAAT MTB", "MTB detected" if pos else "MTB not detected", "MTB not detected", pos, "M. tuberculosis detected")
        qual("Rifampicin resistance", "Not detected" if pos else "Not applicable", "Not detected", False)

    elif code == "BCULT":
        inf = s.get("infection")
        if inf == "typhoid" and rng.random() < 0.5:
            qual("Blood culture", "Growth of Salmonella Typhi; sensitive to ceftriaxone, azithromycin", "No growth after 5 days", True, "Bacteraemia")
        elif inf == "sepsis" and rng.random() < 0.6:
            org = rng.choice(["Escherichia coli", "Klebsiella pneumoniae", "Staphylococcus aureus"])
            qual("Blood culture", f"Growth of {org}; sensitive to meropenem", "No growth after 5 days", True, "Bacteraemia")
        else:
            qual("Blood culture", "No growth after 5 days of incubation", "No growth after 5 days", False)

    elif code == "UCULT":
        pos = s.get("infection") in ("uti", "uti_severe") and rng.random() < 0.75
        qual("Urine culture", "> 10^5 CFU/mL Escherichia coli; sensitive to nitrofurantoin, cefixime" if pos else "No significant growth", "No significant growth", pos, "Significant bacteriuria")

    elif code == "HBSAG":
        pos = s.get("liver") == "chronic_hbv"
        qual("HBsAg", "Reactive" if pos else "Non-reactive", "Non-reactive", pos, "Reactive - hepatitis B infection")

    elif code == "PTINR":
        inr = _r(rng, 1.6, 2.8, 2) if s.get("liver") == "cirrhosis" or s.get("snake") else _normal(rng, 0.9, 1.15, 2)
        num("Prothrombin time", round(12.5 * inr, 1), "seconds", 11.0, 13.5, "11.0-13.5")
        num("INR", inr, "", 0.8, 1.2, "0.8-1.2", crit_hi=4.5)

    elif code == "APTT":
        num("APTT", _r(rng, 62, 115, 0) if s.get("hemophilia") else _normal(rng, 26, 34, 0), "seconds", 25, 35, "25-35")

    elif code == "LIPASE":
        num("Serum lipase", _r(rng, 320, 2400, 0) if s.get("pancreatitis") else _normal(rng, 15, 55, 0), "U/L", 13, 60, "13-60", crit_hi=1000)

    elif code == "LACTATE":
        num("Serum lactate", _r(rng, 2.6, 6.5) if s.get("infection") == "sepsis" else _normal(rng, 0.7, 1.9), "mmol/L", 0.5, 2.2, "0.5-2.2", crit_hi=4.0)

    elif code == "RAF":
        num("Rheumatoid factor", _r(rng, 35, 180, 0) if s.get("ra") else _normal(rng, 2, 12, 0), "IU/mL", None, 14, "< 14")

    elif code == "CALCIUM":
        egfr = s.get("egfr") or 95
        num("Serum calcium", _r(rng, 7.6, 8.5) if egfr < 30 else _normal(rng, 8.7, 10.1), "mg/dL", 8.6, 10.3, "8.6-10.3", crit_lo=7.0, crit_hi=12.0)

    elif code == "PSA":
        v = _r(rng, 12, 85) if s.get("prostate_ca") else (_r(rng, 3.2, 8.5) if s.get("bph") else _normal(rng, 0.4, 3.2))
        f, i = ("H", "Raised - further evaluation advised") if v > 4 else ("N", "Normal")
        out.append(("Total PSA", v, "ng/mL", "0-4.0", f, i))

    elif code == "CEA":
        num("CEA", _r(rng, 8, 65) if s.get("colon_ca") else _normal(rng, 0.5, 2.8), "ng/mL", 0, 3.0, "0-3.0")

    elif code == "PBS":
        if s.get("leukemia"):
            qual("Peripheral smear", f"Blasts {rng.randint(35, 88)}%; thrombocytopenia; normocytic anaemia", "Normocytic normochromic, no abnormal cells", True, "Suggestive of acute leukaemia")
        else:
            qual("Peripheral smear", "Normocytic normochromic RBCs; no abnormal cells", "Normocytic normochromic, no abnormal cells", False)

    elif code == "OGTT":
        gdm = s.get("gdm")
        for p, lo_hi, a, b in [("OGTT fasting", 92, 93, 118), ("OGTT 1 hour", 180, 182, 225), ("OGTT 2 hour", 153, 156, 205)]:
            v = round(rng.uniform(a, b)) if gdm else round(rng.uniform(lo_hi * 0.7, lo_hi * 0.97))
            num(p, v, "mg/dL", None, lo_hi, f"< {lo_hi}", interp="Above GDM threshold" if v > lo_hi else "Normal")

    elif code == "BILI_NEO":
        v = _r(rng, 12.5, 18.5) if s.get("neo_jaundice") else _r(rng, 4, 11)
        num("Total serum bilirubin (neonatal)", v, "mg/dL", None, 12.0, "< 12 (day 3-5, term)", crit_hi=20)

    elif code == "ALBUMIN":
        num("Serum albumin", _r(rng, 2.6, 3.3) if s.get("malnourished") else _normal(rng, 3.6, 4.9), "g/dL", 3.5, 5.0, "3.5-5.0")

    elif code == "FERRITIN":
        lo, hi = (13, 150) if female else (30, 400)
        v = _r(rng, 1500, 5200, 0) if s.get("thal") else (_r(rng, 3, 11, 0) if s.get("iron_low") else _normal(rng, lo, hi, 0))
        num("Serum ferritin", v, "ng/mL", lo, hi, f"{lo}-{hi}")

    elif code == "ANA":
        pos = s.get("sle")
        qual("ANA", f"Positive, titre 1:{rng.choice([320, 640, 1280])}, homogeneous pattern" if pos else "Negative", "Negative", pos, "Positive - supports autoimmune disease")

    elif code == "CERULO":
        num("Serum ceruloplasmin", _r(rng, 4, 12) if s.get("wilson") else _normal(rng, 21, 34), "mg/dL", 20, 35, "20-35")

    elif code == "WBCT":
        bad = s.get("snake")
        qual("20WBCT", "Not clotted" if bad else "Clotted", "Clotted", bad, "Coagulopathy - suggests haemotoxic envenomation")
    return out
