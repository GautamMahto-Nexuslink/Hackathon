"""Diagnosis catalog (WHO ICD-10 codes, as used in India).

Each entry carries public fields (written to diagnoses.csv) and private simulation
hints (department, age/sex limits, labs, imaging, admission/surgery likelihood,
complaint keys for multilingual chief complaints). Codes were chosen to match the
disease name; the validator checks every encounter code against this catalog.
"""
from __future__ import annotations

DX: dict[str, dict] = {}


def dx(key, name, icd, category, chronic, dept, severity, description, symptoms, risks, complaints,
       labs=(), imaging=(), procedures=(), admit=0.0, los=(0, 0), icu=0.0, surgery=None, surgery_p=0.0,
       age=(0, 110), sex=None, season=None, window=None, weight=1.0, followup_months=(3, 12)):
    DX[key] = dict(
        key=key, name=name, icd=icd, category=category, chronic=chronic, dept=dept, severity=severity,
        description=description, symptoms=symptoms, risks=risks, complaints=list(complaints),
        labs=list(labs), imaging=list(imaging), procedures=list(procedures), admit=admit, los=los, icu=icu,
        surgery=surgery, surgery_p=surgery_p, age=age, sex=sex, season=season, window=window, weight=weight,
        followup_months=followup_months,
    )


C, A = True, False
GM, CARD, NEU, ORTHO, PED, OBG = "General Medicine", "Cardiology", "Neurology", "Orthopedics", "Pediatrics", "Obstetrics & Gynecology"
DERM, ONCO, GASTRO, NEPH, PULM, PSY = "Dermatology", "Oncology", "Gastroenterology", "Nephrology", "Pulmonology", "Psychiatry"
GS, EM, OPH, ENT, ENDO, URO, CTS = "General Surgery", "Emergency Medicine", "Ophthalmology", "ENT", "Endocrinology", "Urology", "Cardiothoracic Surgery"

# ---------------------------------------------------------------- Cardiovascular
dx("htn", "Essential (primary) hypertension", "I10", "Cardiovascular", C, GM, "Moderate",
   "Persistently raised arterial blood pressure without an identifiable secondary cause.",
   "Often asymptomatic; headache; dizziness; blurred vision", "Age, obesity, high salt intake, family history, diabetes, smoking",
   ["headache", "dizziness", "checkup"], labs=["KFT", "LIPID", "FBS", "URINE"], procedures=["ECG"], age=(25, 110), weight=14, followup_months=(3, 8))
dx("cad", "Atherosclerotic heart disease (coronary artery disease)", "I25.1", "Cardiovascular", C, CARD, "Severe",
   "Narrowing of coronary arteries by atherosclerotic plaque causing reduced myocardial blood flow.",
   "Exertional chest pain; breathlessness; fatigue", "Hypertension, diabetes, dyslipidaemia, smoking, family history",
   ["chest_pain", "breathlessness"], labs=["LIPID", "FBS", "KFT"], imaging=["ECHO"], procedures=["ECG", "TMT"], age=(35, 110), weight=4, followup_months=(3, 6))
dx("mi", "Acute myocardial infarction", "I21.9", "Cardiovascular", A, CARD, "Critical",
   "Myocardial necrosis due to acute occlusion of a coronary artery.",
   "Severe chest pain radiating to arm/jaw; sweating; breathlessness; nausea", "CAD, hypertension, diabetes, smoking, dyslipidaemia",
   ["chest_pain", "breathlessness"], labs=["TROP", "CBC", "KFT", "ELEC", "LIPID"], imaging=["ECHO", "XR_CHEST"], procedures=["ECG", "CAG"],
   admit=1.0, los=(5, 10), icu=0.85, surgery="ptca", surgery_p=0.65, age=(35, 110), weight=0)
dx("hf", "Heart failure", "I50.9", "Cardiovascular", C, CARD, "Severe",
   "Inability of the heart to pump sufficient blood to meet the body's needs.",
   "Breathlessness on exertion and lying flat; leg swelling; fatigue", "Prior MI, hypertension, valvular disease, cardiomyopathy",
   ["breathlessness", "swelling"], labs=["BNP", "KFT", "ELEC", "CBC"], imaging=["ECHO", "XR_CHEST"], procedures=["ECG"],
   admit=0.25, los=(4, 9), icu=0.3, age=(40, 110), weight=0, followup_months=(2, 4))
dx("af", "Atrial fibrillation and flutter", "I48.9", "Cardiovascular", C, CARD, "Moderate",
   "Irregular, often rapid atrial rhythm increasing stroke risk.",
   "Palpitations; dizziness; breathlessness; fatigue", "Age, hypertension, heart disease, thyroid disease",
   ["palpitations", "dizziness"], labs=["TFT", "KFT", "ELEC"], imaging=["ECHO"], procedures=["ECG", "HOLTER"], age=(45, 110), weight=1.2, followup_months=(3, 6))
dx("arrhythmia", "Cardiac arrhythmia, unspecified", "I49.9", "Cardiovascular", A, CARD, "Mild",
   "Abnormal heart rhythm, usually benign ectopic beats in this dataset.",
   "Palpitations; skipped beats; occasional dizziness", "Caffeine, stress, thyroid disease, electrolyte imbalance",
   ["palpitations"], labs=["TFT", "ELEC"], procedures=["ECG", "HOLTER"], age=(15, 110), weight=1.2)

# ---------------------------------------------------------------- Endocrine
dx("t1dm", "Type 1 diabetes mellitus without complications", "E10.9", "Endocrine", C, ENDO, "Moderate",
   "Autoimmune destruction of pancreatic beta cells causing absolute insulin deficiency.",
   "Excessive thirst; frequent urination; weight loss; fatigue", "Family history, autoimmune predisposition",
   ["fatigue", "weight_loss"], labs=["HBA1C", "FBS", "KFT", "URINE"], admit=0.2, los=(2, 5), age=(2, 35), weight=0.5, followup_months=(3, 4))
dx("t2dm", "Type 2 diabetes mellitus without complications", "E11.9", "Endocrine", C, ENDO, "Moderate",
   "Chronic hyperglycaemia due to insulin resistance and relative insulin deficiency.",
   "Thirst; frequent urination; fatigue; slow wound healing; often asymptomatic", "Obesity, sedentary lifestyle, family history, age, PCOS",
   ["fatigue", "checkup"], labs=["HBA1C", "FBS", "KFT", "LIPID", "URINE"], age=(28, 110), weight=14, followup_months=(3, 6))
dx("t2dm_neuro", "Type 2 diabetes mellitus with neurological complications (diabetic neuropathy)", "E11.4", "Endocrine", C, ENDO, "Moderate",
   "Peripheral nerve damage due to long-standing diabetes.",
   "Burning feet; numbness; tingling; reduced sensation", "Long diabetes duration, poor glycaemic control",
   ["numbness"], labs=["HBA1C", "FBS", "B12", "KFT"], procedures=["NCV"], age=(30, 110), weight=0, followup_months=(3, 6))
dx("t2dm_renal", "Type 2 diabetes mellitus with renal complications (diabetic nephropathy)", "E11.2", "Endocrine", C, NEPH, "Severe",
   "Kidney damage due to diabetes, with albuminuria and declining filtration.",
   "Often silent; swelling of feet; foamy urine", "Long diabetes duration, hypertension, poor control",
   ["swelling", "followup"], labs=["HBA1C", "KFT", "UACR", "ELEC"], age=(30, 110), weight=0, followup_months=(3, 4))
dx("t2dm_eye", "Type 2 diabetes mellitus with ophthalmic complications (diabetic retinopathy)", "E11.3", "Endocrine", C, OPH, "Moderate",
   "Damage to retinal blood vessels due to diabetes.",
   "Blurred vision; floaters; often asymptomatic early", "Diabetes duration, poor glycaemic and BP control",
   ["vision"], labs=["HBA1C"], procedures=["FUNDUS"], age=(30, 110), weight=0, followup_months=(6, 12))
dx("hypothyroid", "Hypothyroidism, unspecified", "E03.9", "Endocrine", C, ENDO, "Mild",
   "Underactive thyroid gland with low thyroid hormone production.",
   "Fatigue; weight gain; cold intolerance; constipation; dry skin", "Female sex, autoimmune thyroiditis, iodine deficiency",
   ["fatigue", "weight_gain"], labs=["TFT", "LIPID", "CBC"], age=(12, 110), weight=3.5, followup_months=(4, 12))
dx("hyperthyroid", "Thyrotoxicosis, unspecified (hyperthyroidism)", "E05.9", "Endocrine", C, ENDO, "Moderate",
   "Overactive thyroid gland producing excess thyroid hormone.",
   "Palpitations; weight loss; heat intolerance; tremor; anxiety", "Female sex, Graves disease, family history",
   ["palpitations", "weight_loss"], labs=["TFT", "CBC"], imaging=["USG_NECK"], age=(15, 80), weight=1.2, followup_months=(2, 4))
dx("pcos", "Polycystic ovarian syndrome", "E28.2", "Endocrine", C, OBG, "Mild",
   "Hormonal disorder with irregular cycles, hyperandrogenism and polycystic ovaries.",
   "Irregular periods; acne; excess hair growth; weight gain", "Obesity, insulin resistance, family history",
   ["irregular_periods"], labs=["FBS", "TFT", "LIPID"], imaging=["USG_PELVIS"], age=(15, 40), sex="Female", weight=3, followup_months=(4, 12))
dx("obesity", "Obesity, unspecified", "E66.9", "Endocrine", C, GM, "Mild",
   "Excess body fat (BMI ≥ 30 kg/m²) increasing cardiometabolic risk.",
   "Weight gain; breathlessness on exertion; joint pain", "Sedentary lifestyle, diet, genetics",
   ["weight_gain"], labs=["FBS", "LIPID", "TFT"], age=(8, 110), weight=3, followup_months=(6, 12))
dx("dyslipidemia", "Hyperlipidaemia, unspecified", "E78.5", "Endocrine", C, GM, "Mild",
   "Raised blood cholesterol and/or triglycerides.",
   "Usually asymptomatic", "Diet, obesity, diabetes, hypothyroidism, genetics",
   ["checkup"], labs=["LIPID", "LFT"], age=(20, 110), weight=4, followup_months=(6, 12))
dx("vitd_def", "Vitamin D deficiency, unspecified", "E55.9", "Endocrine", A, GM, "Mild",
   "Low vitamin D levels causing bone pain and fatigue.",
   "Generalised body ache; fatigue; muscle weakness", "Limited sun exposure, darker skin, vegetarian diet, obesity",
   ["fatigue", "joint_pain"], labs=["VITD", "CBC"], age=(5, 110), weight=4)

# ---------------------------------------------------------------- Respiratory
dx("asthma", "Asthma, unspecified", "J45.9", "Respiratory", C, PULM, "Moderate",
   "Chronic airway inflammation with reversible airflow obstruction.",
   "Wheezing; breathlessness; chest tightness; night-time cough", "Atopy, family history, allergens, air pollution",
   ["breathlessness", "cough"], labs=["CBC"], imaging=["XR_CHEST"], procedures=["PFT"], age=(3, 90), weight=4, followup_months=(4, 9))
dx("asthma_exac", "Acute severe asthma (status asthmaticus)", "J46", "Respiratory", A, PULM, "Severe",
   "Severe asthma attack not responding to usual bronchodilators.",
   "Severe breathlessness; inability to speak full sentences; wheeze", "Poorly controlled asthma, infections, allergen exposure",
   ["breathlessness"], labs=["CBC", "ELEC", "CRP"], imaging=["XR_CHEST"], procedures=["NEB"], admit=0.65, los=(2, 5), icu=0.15, age=(3, 90), weight=0)
dx("copd", "Chronic obstructive pulmonary disease, unspecified", "J44.9", "Respiratory", C, PULM, "Moderate",
   "Progressive airflow limitation, usually due to smoking or biomass smoke exposure.",
   "Chronic cough with sputum; breathlessness; wheeze", "Smoking, biomass fuel exposure, occupational dust",
   ["cough", "breathlessness"], labs=["CBC"], imaging=["XR_CHEST"], procedures=["PFT"], age=(40, 110), weight=3, followup_months=(3, 6))
dx("copd_exac", "COPD with acute exacerbation", "J44.1", "Respiratory", A, PULM, "Severe",
   "Acute worsening of COPD symptoms, often triggered by infection.",
   "Increased breathlessness; more sputum; wheeze", "Infection, pollution, non-adherence",
   ["breathlessness", "cough"], labs=["CBC", "CRP", "ELEC", "KFT"], imaging=["XR_CHEST"], procedures=["NEB"], admit=0.7, los=(3, 8), icu=0.2, age=(40, 110), weight=0)
dx("pneumonia", "Pneumonia, unspecified organism", "J18.9", "Respiratory", A, PULM, "Severe",
   "Infection of the lung parenchyma.",
   "Fever; productive cough; breathlessness; chest pain", "Extremes of age, smoking, diabetes, COPD, immunosuppression",
   ["fever", "cough", "breathlessness"], labs=["CBC", "CRP", "KFT", "ELEC", "BCULT"], imaging=["XR_CHEST"], admit=0.6, los=(4, 9), icu=0.12, weight=3)
dx("bronchitis", "Acute bronchitis, unspecified", "J20.9", "Respiratory", A, GM, "Mild",
   "Inflammation of the bronchi, usually viral.",
   "Cough; mild fever; chest discomfort", "Viral infections, smoking, pollution",
   ["cough", "fever"], labs=["CBC"], weight=4)
dx("tb", "Tuberculosis of lung, confirmed by sputum microscopy", "A15.0", "Respiratory", C, PULM, "Severe",
   "Pulmonary infection with Mycobacterium tuberculosis; curable with a 6-month regimen.",
   "Cough > 2 weeks; evening fever; weight loss; night sweats; haemoptysis", "Close contact, malnutrition, diabetes, HIV, smoking",
   ["cough", "fever", "weight_loss"], labs=["AFB", "CBC", "LFT", "ESR"], imaging=["XR_CHEST"], admit=0.15, los=(4, 10), age=(10, 90), weight=1.5, followup_months=(1, 2))
dx("urti", "Acute upper respiratory infection, unspecified", "J06.9", "Respiratory", A, GM, "Mild",
   "Viral infection of the nose and throat (common cold).",
   "Runny nose; sore throat; sneezing; mild fever", "Seasonal viruses, crowding",
   ["sore_throat", "fever", "cough"], weight=7)
dx("allergic_rhinitis", "Allergic rhinitis, unspecified", "J30.4", "Respiratory", C, ENT, "Mild",
   "IgE-mediated nasal inflammation triggered by allergens.",
   "Sneezing; runny/blocked nose; itchy eyes", "Atopy, dust mites, pollen",
   ["nasal"], labs=["CBC"], age=(4, 80), weight=3, followup_months=(6, 12))
dx("sleep_apnea", "Sleep apnoea", "G47.3", "Respiratory", C, PULM, "Moderate",
   "Repeated airway collapse during sleep causing oxygen drops and poor sleep.",
   "Loud snoring; daytime sleepiness; witnessed apnoeas", "Obesity, male sex, short neck",
   ["sleep"], procedures=["PSG"], age=(30, 90), weight=0.8, followup_months=(6, 12))

# ---------------------------------------------------------------- Gastrointestinal
dx("gastritis", "Gastritis, unspecified", "K29.7", "Gastrointestinal", A, GASTRO, "Mild",
   "Inflammation of the stomach lining.",
   "Epigastric pain/burning; nausea; bloating", "NSAIDs, H. pylori, alcohol, spicy food, stress",
   ["abdominal_pain", "vomiting"], labs=["CBC"], weight=6)
dx("gerd", "Gastro-oesophageal reflux disease without oesophagitis", "K21.9", "Gastrointestinal", C, GASTRO, "Mild",
   "Reflux of stomach acid into the oesophagus.",
   "Heartburn; acid regurgitation; chest burning after meals", "Obesity, late meals, smoking, pregnancy",
   ["abdominal_pain", "chest_pain"], procedures=["UGIE"], age=(18, 110), weight=3, followup_months=(6, 12))
dx("appendicitis", "Acute appendicitis", "K35.8", "Gastrointestinal", A, GS, "Severe",
   "Acute inflammation of the vermiform appendix requiring surgery.",
   "Periumbilical pain shifting to right lower abdomen; fever; vomiting", "Age 10-30, obstruction of appendiceal lumen",
   ["abdominal_pain", "vomiting", "fever"], labs=["CBC", "CRP", "URINE"], imaging=["USG_ABD"], admit=1.0, los=(2, 4),
   surgery="appendectomy", surgery_p=0.97, age=(5, 75), weight=1.5)
dx("hep_b", "Chronic viral hepatitis B without delta-agent", "B18.1", "Gastrointestinal", C, GASTRO, "Moderate",
   "Persistent hepatitis B virus infection of the liver.",
   "Often asymptomatic; fatigue; right upper abdominal discomfort", "Unsafe injections, blood transfusion, vertical transmission",
   ["fatigue", "abdominal_pain"], labs=["LFT", "HBSAG", "CBC"], imaging=["USG_ABD"], age=(15, 90), weight=1, followup_months=(6, 12))
dx("hep_a", "Acute hepatitis A without hepatic coma", "B15.9", "Gastrointestinal", A, GASTRO, "Moderate",
   "Acute viral hepatitis spread by contaminated food and water.",
   "Jaundice; loss of appetite; nausea; dark urine; fever", "Contaminated water, poor sanitation",
   ["fever", "vomiting", "fatigue"], labs=["LFT", "CBC"], imaging=["USG_ABD"], admit=0.2, los=(3, 6), age=(3, 40), weight=1.2)
dx("fatty_liver", "Fatty (change of) liver, not elsewhere classified (NAFLD)", "K76.0", "Gastrointestinal", C, GASTRO, "Mild",
   "Accumulation of fat in liver cells unrelated to heavy alcohol use.",
   "Usually asymptomatic; mild right upper abdominal discomfort", "Obesity, diabetes, dyslipidaemia",
   ["abdominal_pain", "checkup"], labs=["LFT", "LIPID"], imaging=["USG_ABD"], age=(20, 90), weight=3, followup_months=(6, 12))
dx("gallstones", "Calculus of gallbladder without cholecystitis", "K80.2", "Gastrointestinal", A, GS, "Moderate",
   "Stones in the gallbladder causing episodic biliary colic.",
   "Right upper abdominal pain after fatty meals; nausea", "Female sex, obesity, age > 40, pregnancy",
   ["abdominal_pain", "vomiting"], labs=["LFT", "CBC"], imaging=["USG_ABD"], admit=0.0, surgery="lap_chole", surgery_p=0.65, age=(20, 90), weight=2)
dx("cholecystitis", "Calculus of gallbladder with acute cholecystitis", "K80.0", "Gastrointestinal", A, GS, "Severe",
   "Acute inflammation of the gallbladder due to an impacted stone.",
   "Persistent right upper abdominal pain; fever; vomiting", "Gallstones, female sex, obesity",
   ["abdominal_pain", "fever", "vomiting"], labs=["CBC", "LFT", "CRP"], imaging=["USG_ABD"], admit=1.0, los=(3, 6),
   surgery="lap_chole", surgery_p=0.85, age=(20, 90), weight=0.8)
dx("hernia", "Inguinal hernia, without obstruction or gangrene", "K40.9", "Gastrointestinal", A, GS, "Moderate",
   "Protrusion of abdominal contents through the inguinal canal.",
   "Groin swelling increasing on coughing/standing; discomfort", "Male sex, heavy lifting, chronic cough, constipation",
   ["swelling"], labs=["CBC"], imaging=["USG_ABD"], surgery="hernia_repair", surgery_p=0.8, age=(1, 90), sex="Male", weight=1.5)
dx("gastroenteritis", "Diarrhoea and gastroenteritis of presumed infectious origin", "A09", "Gastrointestinal", A, GM, "Mild",
   "Infectious inflammation of the gut causing diarrhoea and vomiting.",
   "Loose stools; vomiting; abdominal cramps; mild fever", "Contaminated food or water",
   ["vomiting", "abdominal_pain"], labs=["CBC", "ELEC"], admit=0.08, los=(1, 3), weight=5)
dx("ibs", "Irritable bowel syndrome without diarrhoea", "K58.9", "Gastrointestinal", C, GASTRO, "Mild",
   "Functional bowel disorder with abdominal pain and altered bowel habit.",
   "Abdominal pain relieved by defecation; bloating; altered stools", "Stress, diet, post-infectious",
   ["abdominal_pain"], labs=["CBC"], age=(18, 70), weight=1.5, followup_months=(6, 12))
dx("hemorrhoids", "Haemorrhoids, unspecified", "K64.9", "Gastrointestinal", A, GS, "Mild",
   "Swollen vascular cushions in the anal canal.",
   "Painless bleeding during defecation; anal discomfort", "Constipation, low-fibre diet, pregnancy",
   ["bleeding"], surgery="hemorrhoidectomy", surgery_p=0.2, age=(20, 90), weight=1.5)
dx("cirrhosis", "Alcoholic cirrhosis of liver", "K70.3", "Gastrointestinal", C, GASTRO, "Severe",
   "Advanced liver scarring due to long-term alcohol use.",
   "Abdominal distension; jaundice; swelling of legs; confusion", "Chronic alcohol use, hepatitis B/C",
   ["swelling", "abdominal_pain"], labs=["LFT", "CBC", "PTINR", "KFT"], imaging=["USG_ABD"], procedures=["UGIE"], admit=0.3, los=(4, 9),
   age=(30, 90), weight=0, followup_months=(2, 4))
dx("pancreatitis", "Acute pancreatitis, unspecified", "K85.9", "Gastrointestinal", A, GASTRO, "Severe",
   "Acute inflammation of the pancreas.",
   "Severe upper abdominal pain radiating to back; vomiting", "Gallstones, alcohol, high triglycerides",
   ["abdominal_pain", "vomiting"], labs=["LIPASE", "CBC", "LFT", "KFT", "CRP"], imaging=["CT_ABD"], admit=1.0, los=(4, 10), icu=0.15, age=(18, 90), weight=0.5)

# ---------------------------------------------------------------- Neurological
dx("migraine", "Migraine, unspecified", "G43.9", "Neurological", C, NEU, "Mild",
   "Recurrent moderate-to-severe headaches, often with nausea and light sensitivity.",
   "Throbbing one-sided headache; nausea; photophobia", "Female sex, family history, stress, sleep loss",
   ["headache", "vomiting"], age=(10, 70), weight=2.5, followup_months=(4, 12))
dx("epilepsy", "Epilepsy, unspecified", "G40.9", "Neurological", C, NEU, "Moderate",
   "Recurrent unprovoked seizures.",
   "Seizures; loss of consciousness; post-ictal confusion", "Brain injury, infections, genetics",
   ["seizure"], labs=["CBC", "ELEC", "LFT"], imaging=["MRI_BRAIN"], procedures=["EEG"], admit=0.15, los=(1, 3), weight=1.5, followup_months=(4, 9))
dx("stroke", "Cerebral infarction, unspecified (ischaemic stroke)", "I63.9", "Neurological", A, NEU, "Critical",
   "Death of brain tissue due to blocked cerebral blood flow.",
   "Sudden weakness of one side; facial droop; slurred speech", "Hypertension, diabetes, AF, smoking, dyslipidaemia",
   ["numbness", "dizziness"], labs=["CBC", "FBS", "LIPID", "KFT", "PTINR"], imaging=["CT_BRAIN", "MRI_BRAIN"], procedures=["ECG", "PHYSIO"],
   admit=1.0, los=(6, 14), icu=0.45, age=(35, 110), weight=0)
dx("tia", "Transient cerebral ischaemic attack, unspecified", "G45.9", "Neurological", A, NEU, "Moderate",
   "Brief episode of neurological dysfunction without permanent infarction.",
   "Transient weakness/numbness; speech difficulty resolving within hours", "Hypertension, diabetes, AF, smoking",
   ["numbness", "dizziness"], labs=["CBC", "FBS", "LIPID"], imaging=["CT_BRAIN"], procedures=["ECG"], admit=0.4, los=(1, 3), age=(40, 110), weight=0.6)
dx("parkinsons", "Parkinson disease", "G20", "Neurological", C, NEU, "Moderate",
   "Progressive degeneration of dopaminergic neurons causing movement disorder.",
   "Tremor at rest; stiffness; slowness of movement; shuffling gait", "Age > 60, male sex",
   ["tremor"], imaging=["MRI_BRAIN"], procedures=["PHYSIO"], age=(55, 110), weight=0.8, followup_months=(3, 6))
dx("alzheimers", "Alzheimer disease, unspecified", "G30.9", "Neurological", C, NEU, "Severe",
   "Progressive neurodegenerative dementia.",
   "Memory loss; confusion; difficulty with daily activities", "Age > 65, family history",
   ["memory"], labs=["B12", "TFT"], imaging=["MRI_BRAIN"], age=(62, 110), weight=0.8, followup_months=(3, 6))
dx("bells_palsy", "Bell palsy", "G51.0", "Neurological", A, NEU, "Moderate",
   "Sudden one-sided facial weakness due to facial nerve inflammation.",
   "Facial droop; inability to close one eye; drooling", "Viral infection, diabetes, pregnancy",
   ["numbness"], age=(10, 90), weight=0.6)

# ---------------------------------------------------------------- Infectious
dx("malaria_vivax", "Plasmodium vivax malaria without complication", "B51.9", "Infectious", A, GM, "Moderate",
   "Mosquito-borne infection with Plasmodium vivax.",
   "Fever with chills and rigors; sweating; headache; body ache", "Monsoon season, mosquito exposure, stagnant water",
   ["fever", "headache"], labs=["MP", "CBC", "LFT"], admit=0.15, los=(2, 4), season=(6, 11), weight=3)
dx("malaria_falc", "Plasmodium falciparum malaria, unspecified", "B50.9", "Infectious", A, GM, "Severe",
   "Potentially severe malaria caused by Plasmodium falciparum.",
   "High fever with chills; vomiting; jaundice; confusion in severe cases", "Monsoon season, travel to endemic areas",
   ["fever", "vomiting"], labs=["MP", "CBC", "LFT", "KFT"], admit=0.65, los=(3, 7), icu=0.12, season=(6, 11), weight=1)
dx("dengue", "Dengue fever [classical dengue]", "A90", "Infectious", A, GM, "Moderate",
   "Mosquito-borne viral infection that can cause low platelets.",
   "High fever; severe body ache; headache behind the eyes; rash", "Monsoon/post-monsoon season, Aedes mosquito exposure",
   ["fever", "headache", "joint_pain"], labs=["DENGUE", "CBC", "LFT"], admit=0.45, los=(3, 6), icu=0.05, season=(7, 11), weight=3)
dx("typhoid", "Typhoid fever", "A01.0", "Infectious", A, GM, "Moderate",
   "Systemic infection with Salmonella Typhi from contaminated food/water.",
   "Step-ladder fever; abdominal pain; loss of appetite; headache", "Contaminated water, street food",
   ["fever", "abdominal_pain"], labs=["WIDAL", "CBC", "LFT", "BCULT"], admit=0.3, los=(3, 7), weight=2)
dx("covid", "COVID-19, virus identified", "U07.1", "Infectious", A, PULM, "Moderate",
   "Infection with SARS-CoV-2 confirmed by RT-PCR.",
   "Fever; cough; sore throat; loss of smell/taste; breathlessness in severe cases", "Exposure; older age, diabetes, obesity raise severity",
   ["fever", "cough", "sore_throat"], labs=["COVID", "CBC", "CRP"], imaging=["XR_CHEST"], admit=0.12, los=(5, 12), icu=0.22,
   window=("2020-03-10", "2023-06-30"), weight=4)
dx("viral_fever", "Viral infection, unspecified (viral fever)", "B34.9", "Infectious", A, GM, "Mild",
   "Self-limiting febrile illness of presumed viral origin.",
   "Fever; body ache; headache; fatigue", "Seasonal viral outbreaks",
   ["fever", "fatigue", "headache"], labs=["CBC"], weight=9)
dx("uti", "Urinary tract infection, site not specified", "N39.0", "Infectious", A, GM, "Mild",
   "Bacterial infection of the urinary tract.",
   "Burning urination; frequency; lower abdominal pain; fever", "Female sex, diabetes, pregnancy, catheter use",
   ["urination", "fever"], labs=["URINE", "UCULT", "CBC"], admit=0.06, los=(2, 4), weight=5)
dx("chickenpox", "Varicella without complication (chickenpox)", "B01.9", "Infectious", A, PED, "Mild",
   "Highly contagious viral infection with itchy vesicular rash.",
   "Fever; itchy blister-like rash", "Non-immune children and adults",
   ["rash", "fever"], age=(1, 40), weight=1.2)
dx("cellulitis", "Cellulitis, unspecified", "L03.9", "Infectious", A, DERM, "Moderate",
   "Bacterial infection of the skin and subcutaneous tissue.",
   "Red, hot, painful, swollen skin; fever", "Wounds, diabetes, obesity, venous insufficiency",
   ["swelling", "fever"], labs=["CBC", "CRP", "FBS"], admit=0.2, los=(3, 6), weight=1.2)
dx("sepsis", "Sepsis, unspecified organism", "A41.9", "Infectious", A, GM, "Critical",
   "Life-threatening organ dysfunction caused by a dysregulated response to infection.",
   "High fever or hypothermia; confusion; low blood pressure; rapid breathing", "Pneumonia, UTI, diabetes, immunosuppression, old age",
   ["fever", "breathlessness"], labs=["CBC", "CRP", "KFT", "ELEC", "BCULT", "LACTATE"], imaging=["XR_CHEST"], admit=1.0, los=(6, 14), icu=0.85, weight=0)

# ---------------------------------------------------------------- Musculoskeletal
dx("oa_knee", "Gonarthrosis [arthrosis of knee], unspecified", "M17.9", "Musculoskeletal", C, ORTHO, "Moderate",
   "Degenerative wear of knee cartilage causing pain and stiffness.",
   "Knee pain on walking/climbing stairs; stiffness; crepitus", "Age > 50, obesity, female sex, prior injury",
   ["joint_pain"], labs=["CBC", "ESR"], imaging=["XR_KNEE"], procedures=["PHYSIO"], surgery="tkr", surgery_p=0.0, age=(45, 110), weight=4, followup_months=(4, 12))
dx("ra", "Rheumatoid arthritis, unspecified", "M06.9", "Musculoskeletal", C, ORTHO, "Moderate",
   "Autoimmune inflammatory arthritis of small joints.",
   "Symmetric joint pain and swelling; morning stiffness > 1 hour", "Female sex, smoking, family history",
   ["joint_pain"], labs=["CBC", "ESR", "CRP", "RAF", "LFT"], imaging=["XR_HANDS"], age=(20, 85), weight=0.8, followup_months=(3, 6))
dx("osteoporosis", "Osteoporosis, unspecified", "M81.9", "Musculoskeletal", C, ORTHO, "Moderate",
   "Reduced bone density increasing fracture risk.",
   "Often silent until fracture; back pain; loss of height", "Post-menopause, age, low vitamin D, steroids",
   ["back_pain", "joint_pain"], labs=["VITD", "CALCIUM"], imaging=["DEXA"], age=(50, 110), weight=2.5, followup_months=(6, 12))
dx("fracture_hip", "Fracture of neck of femur", "S72.0", "Injury", A, ORTHO, "Severe",
   "Break in the femoral neck, typically after a fall in older adults.",
   "Hip pain; inability to bear weight; shortened, externally rotated leg", "Osteoporosis, falls, age",
   ["injury"], labs=["CBC", "KFT", "ELEC", "PTINR"], imaging=["XR_HIP"], admit=1.0, los=(5, 9), surgery="hip_fix", surgery_p=0.9, age=(55, 110), weight=0)
dx("fracture_radius", "Fracture of lower end of radius", "S52.5", "Injury", A, ORTHO, "Moderate",
   "Wrist fracture, usually from a fall on an outstretched hand.",
   "Wrist pain; swelling; deformity", "Falls, osteoporosis, sports",
   ["injury"], labs=["CBC"], imaging=["XR_WRIST"], procedures=["CAST"], admit=0.35, los=(1, 3), surgery="orif_radius", surgery_p=0.35, weight=1.5)
dx("fracture_tibia", "Fracture of shaft of tibia", "S82.2", "Injury", A, ORTHO, "Severe",
   "Fracture of the tibial shaft, commonly from road traffic accidents.",
   "Leg pain; swelling; deformity; inability to walk", "Road traffic accidents, falls, sports",
   ["injury"], labs=["CBC", "KFT"], imaging=["XR_LEG"], admit=1.0, los=(3, 7), surgery="tibia_nail", surgery_p=0.8, age=(12, 80), weight=1)
dx("back_pain", "Low back pain", "M54.5", "Musculoskeletal", A, ORTHO, "Mild",
   "Mechanical pain of the lower back.",
   "Lower back pain worse on bending/lifting; stiffness", "Poor posture, heavy lifting, obesity, sedentary work",
   ["back_pain"], imaging=["XR_LSPINE"], procedures=["PHYSIO"], age=(18, 110), weight=6)
dx("cervical_spondylosis", "Other spondylosis (cervical spondylosis)", "M47.8", "Musculoskeletal", C, ORTHO, "Mild",
   "Age-related degeneration of the cervical spine.",
   "Neck pain and stiffness; pain radiating to shoulders/arms; tingling", "Age, desk work, poor posture",
   ["back_pain", "numbness"], imaging=["XR_CSPINE", "MRI_SPINE"], procedures=["PHYSIO"], age=(30, 110), weight=3, followup_months=(6, 12))
dx("frozen_shoulder", "Adhesive capsulitis of shoulder (frozen shoulder)", "M75.0", "Musculoskeletal", C, ORTHO, "Mild",
   "Painful stiffening of the shoulder joint capsule.",
   "Shoulder pain; restricted movement", "Diabetes, age 40-60, immobilisation",
   ["joint_pain"], procedures=["PHYSIO"], age=(35, 80), weight=0.7, followup_months=(2, 4))
dx("ankle_sprain", "Sprain and strain of ankle", "S93.4", "Injury", A, ORTHO, "Mild",
   "Ligament injury of the ankle.",
   "Ankle pain and swelling after twisting", "Sports, uneven surfaces",
   ["injury"], imaging=["XR_ANKLE"], age=(6, 80), weight=2)

# ---------------------------------------------------------------- Kidney / urology
dx("ckd3", "Chronic kidney disease, stage 3", "N18.3", "Renal", C, NEPH, "Moderate",
   "Moderately reduced kidney function (eGFR 30-59).",
   "Often silent; fatigue; swelling of feet; nocturia", "Diabetes, hypertension, age, nephrotoxic drugs",
   ["fatigue", "swelling"], labs=["KFT", "ELEC", "CBC", "UACR"], imaging=["USG_KUB"], age=(30, 110), weight=1.5, followup_months=(3, 4))
dx("ckd4", "Chronic kidney disease, stage 4", "N18.4", "Renal", C, NEPH, "Severe",
   "Severely reduced kidney function (eGFR 15-29).",
   "Fatigue; swelling; reduced appetite; itching", "Progression of CKD",
   ["fatigue", "swelling"], labs=["KFT", "ELEC", "CBC", "CALCIUM"], imaging=["USG_KUB"], admit=0.15, los=(3, 6), age=(30, 110), weight=0, followup_months=(2, 3))
dx("ckd5", "Chronic kidney disease, stage 5 (end-stage kidney disease)", "N18.5", "Renal", C, NEPH, "Critical",
   "Kidney failure (eGFR < 15) requiring dialysis or transplant.",
   "Breathlessness; swelling; nausea; itching; reduced urine output", "Progression of CKD",
   ["swelling", "breathlessness"], labs=["KFT", "ELEC", "CBC", "CALCIUM"], procedures=["HD"], admit=0.25, los=(3, 7), icu=0.1,
   surgery="av_fistula", surgery_p=0.0, age=(25, 110), weight=0, followup_months=(1, 2))
dx("kidney_stone", "Calculus of kidney", "N20.0", "Renal", A, URO, "Moderate",
   "Stone formation in the kidney causing colicky pain.",
   "Severe colicky flank pain radiating to groin; blood in urine; vomiting", "Low water intake, hot climate, diet, family history",
   ["abdominal_pain", "urination"], labs=["URINE", "KFT", "CALCIUM"], imaging=["USG_KUB", "CT_KUB"], admit=0.3, los=(1, 3),
   surgery="pcnl", surgery_p=0.25, age=(18, 85), weight=2.5)
dx("aki", "Acute kidney failure, unspecified (acute kidney injury)", "N17.9", "Renal", A, NEPH, "Severe",
   "Rapid decline in kidney function over hours to days.",
   "Reduced urine; swelling; nausea; confusion", "Dehydration, sepsis, nephrotoxic drugs",
   ["urination", "vomiting"], labs=["KFT", "ELEC", "CBC", "URINE"], imaging=["USG_KUB"], admit=1.0, los=(3, 8), icu=0.2, weight=0.6)
dx("bph", "Hyperplasia of prostate (benign prostatic hyperplasia)", "N40", "Renal", C, URO, "Mild",
   "Non-cancerous enlargement of the prostate.",
   "Frequent urination at night; weak stream; incomplete emptying", "Age > 50, male sex",
   ["urination"], labs=["PSA", "URINE", "KFT"], imaging=["USG_KUB"], surgery="turp", surgery_p=0.18, age=(50, 110), sex="Male", weight=2, followup_months=(6, 12))

# ---------------------------------------------------------------- Oncology
dx("ca_breast", "Malignant neoplasm of breast, unspecified", "C50.9", "Oncology", C, ONCO, "Critical",
   "Cancer arising from breast tissue.",
   "Painless breast lump; skin dimpling; nipple discharge", "Female sex, age, family history, late first pregnancy",
   ["lump"], labs=["CBC", "LFT", "KFT"], imaging=["MAMMO", "USG_BREAST", "CT_CHEST"], procedures=["BIOPSY", "CHEMO"],
   surgery="mastectomy", surgery_p=0.85, age=(30, 90), sex="Female", weight=0, followup_months=(1, 3))
dx("ca_lung", "Malignant neoplasm of bronchus or lung, unspecified", "C34.9", "Oncology", C, ONCO, "Critical",
   "Primary lung cancer.",
   "Persistent cough; haemoptysis; weight loss; breathlessness", "Smoking, air pollution, occupational exposure",
   ["cough", "weight_loss"], labs=["CBC", "LFT", "KFT"], imaging=["XR_CHEST", "CT_CHEST"], procedures=["BIOPSY", "CHEMO"],
   surgery="lobectomy", surgery_p=0.25, age=(40, 95), weight=0, followup_months=(1, 3))
dx("ca_prostate", "Malignant neoplasm of prostate", "C61", "Oncology", C, ONCO, "Severe",
   "Cancer of the prostate gland.",
   "Urinary symptoms; bone pain in advanced disease; often detected by PSA", "Age > 60, family history",
   ["urination"], labs=["PSA", "CBC", "KFT"], imaging=["MRI_PELVIS"], procedures=["BIOPSY"], surgery="prostatectomy", surgery_p=0.35,
   age=(50, 100), sex="Male", weight=0, followup_months=(3, 6))
dx("ca_colon", "Malignant neoplasm of colon, unspecified", "C18.9", "Oncology", C, ONCO, "Critical",
   "Colorectal adenocarcinoma.",
   "Change in bowel habit; blood in stool; weight loss; anaemia", "Age, low-fibre diet, family history, IBD",
   ["abdominal_pain", "weight_loss", "bleeding"], labs=["CBC", "LFT", "CEA"], imaging=["CT_ABD"], procedures=["COLONOSCOPY", "CHEMO"],
   surgery="hemicolectomy", surgery_p=0.75, age=(35, 95), weight=0, followup_months=(1, 3))
dx("ca_oral", "Malignant neoplasm of mouth, unspecified", "C06.9", "Oncology", C, ONCO, "Critical",
   "Oral cavity cancer, strongly linked to tobacco chewing.",
   "Non-healing mouth ulcer; lump; difficulty chewing", "Tobacco chewing, smoking, alcohol, betel nut",
   ["lump"], labs=["CBC", "LFT"], imaging=["CT_NECK"], procedures=["BIOPSY", "RT"], surgery="wle_oral", surgery_p=0.65,
   age=(30, 90), weight=0, followup_months=(1, 3))
dx("ca_cervix", "Malignant neoplasm of cervix uteri, unspecified", "C53.9", "Oncology", C, ONCO, "Critical",
   "Cancer of the uterine cervix, linked to HPV infection.",
   "Post-coital or intermenstrual bleeding; discharge; pelvic pain", "HPV infection, multiple pregnancies, smoking",
   ["bleeding"], labs=["CBC", "KFT"], imaging=["MRI_PELVIS"], procedures=["BIOPSY", "RT", "CHEMO"], surgery="radical_hysterectomy",
   surgery_p=0.4, age=(30, 85), sex="Female", weight=0, followup_months=(1, 3))
dx("all", "Acute lymphoblastic leukaemia", "C91.0", "Oncology", C, ONCO, "Critical",
   "Cancer of lymphoid precursor cells in the bone marrow, commonest childhood cancer.",
   "Fever; pallor; bruising; bone pain; enlarged lymph nodes", "Age 2-10, genetic syndromes",
   ["fever", "fatigue"], labs=["CBC", "PBS", "LFT", "KFT"], procedures=["BMA", "CHEMO"], admit=1.0, los=(10, 25), icu=0.1,
   age=(2, 25), weight=0, followup_months=(1, 2))
dx("aml", "Acute myeloblastic leukaemia", "C92.0", "Oncology", C, ONCO, "Critical",
   "Aggressive cancer of myeloid precursor cells.",
   "Fatigue; fever; bleeding gums; infections", "Age > 60, prior chemotherapy, benzene exposure",
   ["fever", "fatigue", "bleeding"], labs=["CBC", "PBS", "LFT", "KFT"], procedures=["BMA", "CHEMO"], admit=1.0, los=(14, 30), icu=0.2,
   age=(20, 95), weight=0, followup_months=(1, 2))

# ---------------------------------------------------------------- Mental health
dx("gad", "Generalized anxiety disorder", "F41.1", "Mental Health", C, PSY, "Mild",
   "Persistent, excessive worry affecting daily functioning.",
   "Restlessness; worry; poor sleep; palpitations; muscle tension", "Stress, family history, trauma",
   ["anxiety", "sleep"], labs=["TFT"], age=(14, 90), weight=1.5, followup_months=(2, 6))
dx("depression", "Depressive episode, unspecified", "F32.9", "Mental Health", C, PSY, "Moderate",
   "Persistent low mood and loss of interest.",
   "Low mood; loss of interest; fatigue; sleep and appetite changes", "Stress, chronic illness, family history",
   ["low_mood", "sleep"], labs=["TFT", "B12"], age=(14, 95), weight=1.5, followup_months=(1, 4))
dx("bipolar", "Bipolar affective disorder, unspecified", "F31.9", "Mental Health", C, PSY, "Severe",
   "Recurrent episodes of mania/hypomania and depression.",
   "Periods of elevated mood, reduced sleep, impulsivity alternating with depression", "Family history",
   ["low_mood", "sleep"], labs=["TFT", "LFT", "LIPID", "FBS"], admit=0.15, los=(7, 18), age=(16, 75), weight=0.6, followup_months=(1, 3))
dx("insomnia", "Insomnia (disorder of initiating and maintaining sleep)", "G47.0", "Mental Health", C, PSY, "Mild",
   "Persistent difficulty falling or staying asleep.",
   "Difficulty sleeping; daytime fatigue; irritability", "Stress, shift work, screen use, anxiety",
   ["sleep"], age=(16, 110), weight=1.2, followup_months=(2, 6))
dx("alcohol_dep", "Mental and behavioural disorders due to use of alcohol, dependence syndrome", "F10.2", "Mental Health", C, PSY, "Moderate",
   "Compulsive alcohol use with tolerance and withdrawal.",
   "Craving; tremors in the morning; inability to cut down", "Family history, stress, peer influence",
   ["anxiety", "sleep"], labs=["LFT", "CBC"], admit=0.2, los=(7, 14), age=(20, 80), weight=0.8, followup_months=(1, 3))

# ---------------------------------------------------------------- Dermatology
dx("atopic_derm", "Atopic dermatitis, unspecified", "L20.9", "Dermatology", C, DERM, "Mild",
   "Chronic itchy inflammatory skin condition (eczema).", "Dry itchy skin; red patches; flexural rash",
   "Atopy, family history", ["rash"], age=(0, 60), weight=1.2, followup_months=(4, 12))
dx("psoriasis", "Psoriasis vulgaris", "L40.0", "Dermatology", C, DERM, "Moderate",
   "Chronic immune-mediated disease with scaly plaques.", "Well-defined red scaly plaques on elbows, knees, scalp",
   "Family history, stress, smoking, obesity", ["rash"], labs=["LIPID"], age=(12, 90), weight=1, followup_months=(3, 6))
dx("tinea", "Tinea corporis (ringworm)", "B35.4", "Dermatology", A, DERM, "Mild",
   "Superficial fungal infection of the skin.", "Itchy ring-shaped rash with raised edge",
   "Humidity, sweating, sharing clothes", ["rash"], weight=4)
dx("acne", "Acne vulgaris", "L70.0", "Dermatology", A, DERM, "Mild",
   "Inflammation of pilosebaceous units.", "Comedones; papules; pustules on face",
   "Adolescence, hormones, oily skin", ["rash"], age=(12, 35), weight=2.5)
dx("urticaria", "Urticaria, unspecified", "L50.9", "Dermatology", A, DERM, "Mild",
   "Transient itchy wheals.", "Itchy raised wheals appearing and fading within hours",
   "Allergens, drugs, infections", ["rash"], weight=1.5)
dx("scabies", "Scabies", "B86", "Dermatology", A, DERM, "Mild",
   "Contagious skin infestation by Sarcoptes scabiei.", "Intense night-time itching; burrows between fingers",
   "Crowding, close contact", ["rash"], age=(0, 80), weight=1)

# ---------------------------------------------------------------- Eye
dx("cataract", "Senile cataract, unspecified", "H25.9", "Ophthalmology", C, OPH, "Moderate",
   "Age-related clouding of the eye lens.", "Gradual painless blurring of vision; glare; poor night vision",
   "Age > 55, diabetes, smoking, UV exposure", ["vision"], procedures=["FUNDUS"], surgery="cataract", surgery_p=0.85,
   age=(50, 110), weight=3, followup_months=(3, 9))
dx("glaucoma", "Glaucoma, unspecified", "H40.9", "Ophthalmology", C, OPH, "Moderate",
   "Optic nerve damage usually associated with raised eye pressure.", "Often silent; gradual loss of side vision",
   "Age, family history, diabetes, myopia", ["vision"], procedures=["TONOMETRY"], age=(40, 110), weight=1.2, followup_months=(3, 6))
dx("conjunctivitis", "Conjunctivitis, unspecified", "H10.9", "Ophthalmology", A, OPH, "Mild",
   "Inflammation of the conjunctiva.", "Red eye; watering; discharge; grittiness",
   "Infection, allergy, contact", ["vision"], weight=2.5)
dx("myopia", "Myopia", "H52.1", "Ophthalmology", C, OPH, "Mild",
   "Short-sightedness.", "Difficulty seeing distant objects; eye strain; headache",
   "Family history, near work, screen time", ["vision", "headache"], age=(5, 45), weight=2, followup_months=(12, 18))

# ---------------------------------------------------------------- ENT
dx("otitis_media", "Otitis media, unspecified", "H66.9", "ENT", A, ENT, "Mild",
   "Middle-ear infection.", "Ear pain; fever; reduced hearing; irritability in children",
   "Young age, URTI, bottle feeding, passive smoking", ["ear_pain", "fever"], age=(0, 60), weight=2.5)
dx("tonsillitis", "Acute tonsillitis, unspecified", "J03.9", "ENT", A, ENT, "Mild",
   "Infection of the palatine tonsils.", "Sore throat; pain on swallowing; fever; swollen tonsils",
   "Childhood, close contact", ["sore_throat", "fever"], labs=["CBC"], surgery="tonsillectomy", surgery_p=0.06, age=(3, 40), weight=3)
dx("sinusitis", "Chronic sinusitis, unspecified", "J32.9", "ENT", C, ENT, "Mild",
   "Persistent inflammation of the paranasal sinuses (> 12 weeks).", "Nasal blockage; facial pressure; post-nasal drip",
   "Allergic rhinitis, deviated septum, pollution", ["headache", "nasal"], imaging=["CT_PNS"], surgery="fess", surgery_p=0.1,
   age=(12, 80), weight=1.5, followup_months=(4, 12))
dx("hearing_loss", "Hearing loss, unspecified", "H91.9", "ENT", C, ENT, "Mild",
   "Reduced hearing, commonly age-related.", "Difficulty hearing conversations; tinnitus",
   "Age, noise exposure, ototoxic drugs", ["hearing"], procedures=["AUDIOMETRY"], age=(50, 110), weight=1.5, followup_months=(12, 24))
dx("dns", "Deviated nasal septum", "J34.2", "ENT", C, ENT, "Mild",
   "Deviation of the nasal septum causing obstruction.", "Nasal blockage on one side; snoring; recurrent sinusitis",
   "Trauma, congenital", ["nasal"], surgery="septoplasty", surgery_p=0.35, age=(14, 70), weight=0.8)

# ---------------------------------------------------------------- Obstetric / gynaecology
dx("pregnancy", "Supervision of normal pregnancy, unspecified", "Z34.9", "Obstetric", A, OBG, "Mild",
   "Routine antenatal care.", "Amenorrhoea; nausea in early pregnancy",
   "Not applicable", ["pregnancy_check"], labs=["CBC", "FBS", "URINE", "TFT"], imaging=["USG_OB"], age=(18, 44), sex="Female", weight=0)
dx("gdm", "Diabetes mellitus arising in pregnancy (gestational diabetes)", "O24.4", "Obstetric", A, OBG, "Moderate",
   "Glucose intolerance first recognised during pregnancy.", "Usually asymptomatic; detected on screening",
   "Obesity, family history of diabetes, PCOS, age > 30", ["pregnancy_check"], labs=["OGTT", "FBS", "HBA1C"], imaging=["USG_OB"],
   age=(18, 44), sex="Female", weight=0)
dx("preeclampsia", "Pre-eclampsia, unspecified", "O14.9", "Obstetric", A, OBG, "Severe",
   "Pregnancy-induced hypertension with proteinuria after 20 weeks.", "Headache; swelling; blurred vision; high BP",
   "First pregnancy, obesity, chronic hypertension, age > 35", ["headache", "swelling"], labs=["CBC", "LFT", "KFT", "URINE"],
   imaging=["USG_OB"], admit=0.6, los=(2, 5), age=(18, 44), sex="Female", weight=0)
dx("delivery_normal", "Single spontaneous delivery", "O80.9", "Obstetric", A, OBG, "Mild",
   "Uncomplicated vaginal delivery of a single baby.", "Labour pains",
   "Not applicable", ["pregnancy_check"], labs=["CBC"], admit=1.0, los=(1, 3), age=(18, 44), sex="Female", weight=0)
dx("delivery_cs", "Single delivery by caesarean section", "O82.9", "Obstetric", A, OBG, "Moderate",
   "Delivery of a single baby by lower-segment caesarean section.", "Labour pains or planned elective caesarean",
   "Previous caesarean, fetal distress, malpresentation, failed progress", ["pregnancy_check"], labs=["CBC", "PTINR"], admit=1.0,
   los=(3, 5), surgery="lscs", surgery_p=1.0, age=(18, 44), sex="Female", weight=0)
dx("fibroid", "Leiomyoma of uterus, unspecified (uterine fibroid)", "D25.9", "Obstetric", C, OBG, "Moderate",
   "Benign smooth-muscle tumour of the uterus.", "Heavy menstrual bleeding; pelvic pressure; anaemia",
   "Age 30-50, obesity, family history", ["bleeding", "abdominal_pain"], labs=["CBC"], imaging=["USG_PELVIS"],
   surgery="hysterectomy", surgery_p=0.4, age=(28, 55), sex="Female", weight=1.5, followup_months=(6, 12))

# ---------------------------------------------------------------- Pediatric
dx("newborn", "Liveborn infant, born in hospital (newborn examination)", "Z38.0", "Pediatric", A, PED, "Mild",
   "Routine examination of a healthy newborn.", "Not applicable", "Not applicable", ["checkup"], age=(0, 0), weight=0)
dx("neonatal_jaundice", "Neonatal jaundice, unspecified", "P59.9", "Pediatric", A, PED, "Mild",
   "Yellow discolouration of a newborn due to raised bilirubin.", "Yellow skin and eyes in the first week",
   "Prematurity, breastfeeding, blood group incompatibility", ["checkup"], labs=["BILI_NEO"], procedures=["PHOTO"], admit=0.6, los=(1, 3), age=(0, 0), weight=0)
dx("bronchiolitis", "Acute bronchiolitis, unspecified", "J21.9", "Pediatric", A, PED, "Moderate",
   "Viral lower respiratory infection of infants.", "Cough; wheeze; fast breathing; feeding difficulty",
   "Age < 2, winter, prematurity", ["cough", "breathlessness"], labs=["CBC"], imaging=["XR_CHEST"], procedures=["NEB"], admit=0.4, los=(2, 4),
   age=(0, 2), weight=3)
dx("rotavirus", "Rotaviral enteritis", "A08.0", "Pediatric", A, PED, "Moderate",
   "Viral gastroenteritis of young children.", "Watery diarrhoea; vomiting; fever; dehydration",
   "Age < 5, unvaccinated", ["vomiting", "fever"], labs=["ELEC", "CBC"], admit=0.3, los=(1, 3), age=(0, 5), weight=2.5)
dx("febrile_seizure", "Febrile convulsions", "R56.0", "Pediatric", A, PED, "Moderate",
   "Seizure triggered by fever in a young child.", "Generalised seizure with fever, usually brief",
   "Age 6 months-5 years, family history", ["seizure", "fever"], labs=["CBC", "ELEC"], admit=0.5, los=(1, 2), age=(0, 5), weight=1)
dx("measles", "Measles without complication", "B05.9", "Pediatric", A, PED, "Moderate",
   "Highly contagious viral infection with rash.", "Fever; cough; red eyes; spreading rash",
   "Unvaccinated children", ["fever", "rash"], admit=0.15, los=(2, 4), age=(0, 15), weight=0.5)
dx("malnutrition", "Moderate protein-energy malnutrition", "E44.0", "Pediatric", A, PED, "Moderate",
   "Inadequate nutrition causing poor growth.", "Poor weight gain; thinness; fatigue",
   "Poverty, poor diet, recurrent infections", ["weight_loss"], labs=["CBC", "ALBUMIN"], age=(0, 12), weight=1)
dx("adhd", "Disturbance of activity and attention (ADHD)", "F90.0", "Pediatric", C, PSY, "Mild",
   "Neurodevelopmental disorder of attention and hyperactivity.", "Inattention; hyperactivity; impulsivity",
   "Family history, prematurity", ["behaviour"], age=(5, 16), weight=1, followup_months=(3, 6))
dx("well_child", "Routine child health examination", "Z00.1", "Preventive", A, PED, "Mild",
   "Scheduled growth, development and immunisation check.", "Not applicable", "Not applicable",
   ["checkup"], age=(0, 17), weight=0)

# ---------------------------------------------------------------- Haematology
dx("iron_def_anemia", "Iron deficiency anaemia, unspecified", "D50.9", "Hematology", A, GM, "Mild",
   "Low haemoglobin due to iron deficiency.", "Fatigue; pallor; breathlessness on exertion; brittle nails",
   "Menstruation, pregnancy, poor diet, worm infestation, GI blood loss", ["fatigue", "dizziness"], labs=["CBC", "FERRITIN"], weight=5)
dx("b12_def", "Vitamin B12 deficiency anaemia, unspecified", "D51.9", "Hematology", A, GM, "Mild",
   "Anaemia due to low vitamin B12.", "Fatigue; tingling in hands/feet; memory problems",
   "Vegetarian diet, metformin, atrophic gastritis", ["fatigue", "numbness"], labs=["CBC", "B12"], weight=2)
dx("thalassemia", "Beta thalassaemia (major)", "D56.1", "Hematology", C, PED, "Severe",
   "Inherited haemoglobin disorder requiring regular blood transfusions.", "Severe anaemia; poor growth; enlarged spleen",
   "Inherited (both parents carriers)", ["fatigue"], labs=["CBC", "FERRITIN", "LFT"], procedures=["TRANSFUSION"], age=(0, 30), weight=0, followup_months=(1, 1))
dx("sickle_cell", "Sickle-cell anaemia without crisis", "D57.1", "Hematology", C, GM, "Moderate",
   "Inherited haemoglobinopathy causing chronic anaemia and pain crises.", "Anaemia; episodes of bone pain; jaundice",
   "Inherited; tribal belts of central India", ["joint_pain", "fatigue"], labs=["CBC", "LFT"], admit=0.2, los=(2, 5), age=(0, 60), weight=0, followup_months=(2, 4))
dx("hemophilia_a", "Hereditary factor VIII deficiency (haemophilia A)", "D66", "Hematology", C, PED, "Severe",
   "X-linked bleeding disorder due to factor VIII deficiency.", "Joint bleeds; prolonged bleeding after injury",
   "Inherited (X-linked), male sex", ["joint_pain", "bleeding"], labs=["CBC", "APTT"], procedures=["FACTOR8"], age=(0, 60), sex="Male", weight=0, followup_months=(2, 4))

# ---------------------------------------------------------------- Rare / autoimmune
dx("sle", "Systemic lupus erythematosus, unspecified", "M32.9", "Autoimmune", C, GM, "Severe",
   "Multisystem autoimmune disease.", "Joint pain; facial rash; fatigue; mouth ulcers; fever",
   "Female sex, age 15-45", ["joint_pain", "rash"], labs=["CBC", "ANA", "KFT", "URINE", "ESR"], age=(15, 60), sex="Female", weight=0, followup_months=(2, 4))
dx("myasthenia", "Myasthenia gravis", "G70.0", "Neurological", C, NEU, "Severe",
   "Autoimmune neuromuscular disease causing fatigable weakness.", "Drooping eyelids; double vision; weakness worse later in day",
   "Autoimmune, thymoma", ["fatigue"], imaging=["CT_CHEST"], procedures=["NCV"], age=(18, 80), weight=0, followup_months=(2, 4))
dx("ms", "Multiple sclerosis", "G35", "Neurological", C, NEU, "Severe",
   "Immune-mediated demyelinating disease of the central nervous system.", "Visual disturbance; numbness; weakness; balance problems",
   "Female sex, age 20-40", ["numbness", "vision"], imaging=["MRI_BRAIN"], age=(18, 60), weight=0, followup_months=(3, 6))
dx("wilson", "Disorders of copper metabolism (Wilson disease)", "E83.0", "Endocrine", C, GASTRO, "Severe",
   "Inherited copper accumulation in liver and brain.", "Liver dysfunction; tremor; behaviour change; Kayser-Fleischer rings",
   "Inherited (autosomal recessive)", ["fatigue", "tremor"], labs=["LFT", "CERULO"], age=(5, 40), weight=0, followup_months=(3, 6))

# ---------------------------------------------------------------- Injury / emergency
dx("concussion", "Concussion", "S06.0", "Injury", A, EM, "Moderate",
   "Mild traumatic brain injury after head trauma.", "Headache; brief confusion; dizziness; vomiting after head injury",
   "Falls, road accidents, sports", ["injury", "headache"], imaging=["CT_BRAIN"], admit=0.3, los=(1, 2), weight=1)
dx("open_wound", "Open wound of unspecified body region", "T14.1", "Injury", A, EM, "Mild",
   "Laceration requiring cleaning and suturing.", "Bleeding cut; pain",
   "Accidents at home or work", ["injury"], procedures=["SUTURE", "TT"], weight=3)
dx("burn", "Burn of unspecified body region, unspecified degree", "T30.0", "Injury", A, EM, "Moderate",
   "Thermal skin injury.", "Painful red/blistered skin after contact with heat",
   "Cooking accidents, hot liquids", ["injury"], procedures=["DRESSING", "TT"], admit=0.15, los=(3, 10), weight=0.8)
dx("snakebite", "Toxic effect of snake venom", "T63.0", "Injury", A, EM, "Severe",
   "Envenomation after snake bite, common in rural India.", "Pain and swelling at bite site; bleeding; drooping eyelids",
   "Farming, walking barefoot at night", ["injury"], labs=["CBC", "PTINR", "KFT", "WBCT"], procedures=["ASV"], admit=1.0, los=(2, 6), icu=0.25,
   age=(8, 80), weight=0.4)
dx("polytrauma", "Multiple injuries, unspecified (road traffic accident)", "T07", "Injury", A, EM, "Critical",
   "Multiple significant injuries from a road traffic accident.", "Multiple wounds; fractures; reduced consciousness",
   "Road traffic accidents, no helmet/seatbelt", ["injury"], labs=["CBC", "KFT", "ELEC", "PTINR"], imaging=["CT_BRAIN", "XR_CHEST", "CT_ABD"],
   admit=1.0, los=(7, 20), icu=0.7, surgery="ex_lap", surgery_p=0.35, age=(14, 85), weight=0)
dx("dog_bite", "Contact with and exposure to rabies (dog bite)", "Z20.3", "Injury", A, EM, "Mild",
   "Dog bite requiring wound care and anti-rabies vaccination.", "Bite wound; bleeding",
   "Stray dogs", ["injury"], procedures=["ARV", "DRESSING"], weight=1.5)

# ---------------------------------------------------------------- Preventive / routine
dx("checkup", "General medical examination (routine health check-up)", "Z00.0", "Preventive", A, GM, "Mild",
   "Routine adult health examination with screening investigations.", "Not applicable", "Not applicable",
   ["checkup"], labs=["CBC", "FBS", "LIPID", "URINE"], age=(18, 110), weight=0)
dx("vax_influenza", "Need for immunization against influenza", "Z25.1", "Preventive", A, GM, "Mild",
   "Visit for seasonal influenza vaccination.", "Not applicable", "Not applicable", ["checkup"], weight=0)
dx("vax_covid", "Need for immunization against other specified single viral diseases (COVID-19 vaccination)", "Z25.8", "Preventive", A, GM, "Mild",
   "Visit for COVID-19 vaccination.", "Not applicable", "Not applicable", ["checkup"], weight=0)

# Diagnoses that can be sampled as spontaneous acute illnesses (weight > 0 and acute)
ACUTE_POOL = [k for k, d in DX.items() if not d["chronic"] and d["weight"] > 0]
# Chronic conditions sampled as a patient's "own" chronic disease (complications come via progression rules)
CHRONIC_POOL = [k for k, d in DX.items() if d["chronic"] and d["weight"] > 0 and k not in {"oa_knee"}] + ["oa_knee"]
RARE_POOL = ["thalassemia", "sickle_cell", "hemophilia_a", "sle", "myasthenia", "ms", "wilson"]
CANCERS = ["ca_breast", "ca_lung", "ca_prostate", "ca_colon", "ca_oral", "ca_cervix", "all", "aml"]


def eligible(key: str, age: int, sex: str) -> bool:
    d = DX[key]
    if d["sex"] and d["sex"] != sex:
        return False
    return d["age"][0] <= age <= d["age"][1]
