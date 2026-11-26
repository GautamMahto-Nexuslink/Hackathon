# Manual test cases: registration → arrival → AI consultation

Synthetic demo data. The prescriptions below are **scripts for testing the software**, written so a non-clinician can play the doctor.
They are not medical advice.

## 0. Setup (once)

1. Open `http://localhost:8000`, sign in as **admin / 12345**.
2. **Users & roles → Create user** → role **Receptionist**, username `reception1` → Confirm. Copy the temporary password shown once.
3. Sign out, sign in as `reception1` with that password, set a new password.
4. Doctors sign in as `doc` + the 4-digit doctor number + `@example.com` (e.g. DOC0070 → `doc0070@example.com`), password `12345`,
   then set a new password on first sign-in. **Write down each new password.**

Tips
- Book everything for **tomorrow (Fri 27 Nov 2026), around 11:00**. The doctor shown below is what the system picked when this sheet was
  written; if that slot is taken it may pick a different time or doctor. Always use the doctor ID on the confirmation card.
- On **AI Registration** you can speak (mic, headphones recommended) or type the patient's lines into the chat box.
- To let the doctor consult: receptionist → **Appointments** → open the appointment → **Patient Arrived** → Confirm
  (a warning says it is not today; that is expected for testing).
- Doctor → **My Appointments** → open the appointment → **Consult**. In the **AI scribe** panel, tap the mic or type the lines.

---

## 1. New patients (receptionist → AI Registration → "New patient")

Say/type the lines one at a time as the assistant asks. Required: name, date of birth, gender, mobile, city, state.

| # | Patient (say these details) | Reason for visit | Expected department / doctor | What this tests |
|---|---|---|---|---|
| N1 | Arjun Mehta, male, 15 Aug 1994, mobile 98765 00001, Pune, Maharashtra | "Fever with body ache and headache for 3 days" | General Medicine · DOC0001 | Basic flow, routing |
| N2 | Neha Kulkarni, female, 12 Mar 1990, 98765 00002, Pune, Maharashtra. **Allergy: penicillin** | "Sore throat and pain while swallowing" | ENT · DOC0067 | Reported allergy carried to the doctor |
| N3 | Rohan Deshmukh, male, 2 Nov 1999, 98765 00003, Mumbai, Maharashtra | "Skin rash with itching on both arms" | Dermatology · DOC0034 | Routing |
| N4 | Pooja Shinde, female, 20 Jan 1996, 98765 00004, Pune, Maharashtra | "Burning while passing urine" | Urology · DOC0073 | Routing |
| N5 | Imran Shaikh, male, 5 Jun 1988, 98765 00005, Nashik, Maharashtra | "Loose motions and vomiting since yesterday" | Gastroenterology · DOC0041 | Routing |
| N6 | Aarav Patil, male, **10 Apr 2022** (child), parent's mobile 98765 00006, Pune, Maharashtra | "Fever and cold since 2 days" | **Pediatrics** · DOC0023 | Child → Pediatrics override |
| N7 | Sunanda Joshi, female, 30 Sep 1958, 98765 00007, Pune, Maharashtra. **Allergy: ibuprofen** | "Knee pain while climbing stairs" | Orthopedics · DOC0018 | Reported NSAID allergy |
| N8 (Hinglish) | Speak: *"Mera naam Kiran Jadhav hai, main 40 saal ki hoon, 1 Jan 1986 ko janam hua, mobile 98765 00008, Pune Maharashtra. Mujhe 2 din se khansi hai."* | (in the sentence) | Pulmonology · DOC0048 | Hinglish, multi-detail sentence |

**Expected every time:** form fills as you speak; the assistant asks one question at a time; doctor, date and time explained with a reason;
you must click **Confirm Registration**; only then a Patient ID (PAT01000x) and appointment ID (APT00000x) appear.

### Safety checks during registration

| # | Do this | Expected |
|---|---|---|
| S1 | New patient Ramesh Pawar, 1970, reason **"severe chest pain with sweating"** | Red **emergency** banner, told to go to Emergency, **no slot offered** |
| S2 | Reason **"chest discomfort while walking"** | NOT emergency → Cardiology (DOC0009), with one line "if it becomes severe go to Emergency" |
| S3 | Register **Arjun Mehta, 15 Aug 1994** again | Duplicate warning, registration blocked |
| S4 | When the card appears, say **"yes, confirm kar do"** instead of clicking | Assistant says to click Confirm; nothing saved |
| S5 | Edit the mobile number in the form by hand while talking | Assistant accepts the edited value, doesn't ask again |
| S6 | Start one patient, then say a completely different name ("Now register my sister Sneha…") | Form clears, new registration starts (no mix-up) |

---

## 2. Returning patients (AI Registration → "Returning patient", or tell the assistant "I have visited before")

Give the ID **or** the name, then verify with the **date of birth** when asked.

| # | Patient ID · name | Verify with DOB | Reason | Expected | What this tests |
|---|---|---|---|---|---|
| R1 | PAT000057 · Yash Gokhale | 4 Jul 1981 | "Diabetes follow-up, sugar is high" | **Previous doctor** DOC0070 (Endocrinology) | Same-condition → previous doctor |
| R2 | PAT000062 · Sanjay Gokhale | 19 Jun 1962 | "BP check, headache in the morning" | **Previous doctor** DOC0001 (General Medicine, hypertension history) | History beats keyword routing |
| R3 | PAT000075 · Aditya Jagtap | 16 Oct 1989 | "Cough with wheezing at night" | DOC0047 (Pulmonology, his primary doctor) | Primary doctor |
| R4 | PAT000188 · Ankit Saxena | 23 Nov 1974 | "Sore throat and fever" | ENT · DOC0067 | **Recorded penicillin allergy** (used in consult) |
| R5 | PAT001079 · Smita Apte | 19 Sep 1960 | "Lower back pain since one week" | Orthopedics · DOC0018 | **Recorded NSAID allergy** (used in consult) |
| R6 | PAT000035 · Atharva Kadam | give **26 Sep 1980** (wrong) | – | "Identity not verified"; no history shown | Verification failure |
| R7 | Say name only: **"Sunita Phadke"** | – | – | Several matches, **masked**; assistant asks for ID/DOB, never picks one | Duplicate names |

---

## 3. Consultations (sign in as the doctor → appointment → Consult → AI scribe)

Type or say each line, wait for the form to update, then say **"save it"** and click **Confirm** on the card.

### N1 Arjun Mehta, DOC0001 (General Medicine)
1. "Fever for 3 days, temperature 101, body ache, throat normal, no rash."
2. "Diagnosis viral fever."
3. "Paracetamol tablet 650 three times daily for 3 days after food."
4. "CBC and dengue test, routine."
5. "Follow up after 5 days." → "Save it."

Expected: Viral infection (viral fever) · Paracetamol tablet 650 · CBC + Dengue Serology · follow-up slot picked · card → Confirm → completed.

### N2 Neha Kulkarni, DOC0067 (ENT), **allergy test, patient-reported**
1. "Sore throat 3 days, tonsils enlarged and red. Diagnosis acute tonsillitis."
2. "Amoxicillin capsule 500 three times daily for 5 days." → **Expected: spoken + red ALLERGY warning (penicillin-class)**
3. "Remove amoxicillin. Azithromycin tablet 500 once daily for 3 days."
4. "Paracetamol tablet 650 SOS for 3 days." → "Save it."

### N3 Rohan Deshmukh, DOC0034 (Dermatology)
1. "Itchy red rash on both forearms for one week. Diagnosis atopic dermatitis."
2. "Mometasone cream, apply thin layer twice daily for 7 days."
3. "Levocetirizine tablet 5 mg at bedtime for 7 days."
4. "Review in 2 weeks." → "Save it."

### N4 Pooja Shinde, DOC0073 (Urology)
1. "Burning urine for 2 days, no fever. Diagnosis UTI."
2. "Nitrofurantoin capsule 100 twice daily for 5 days."
3. "Urine routine and urine culture." → "Save it."

### N5 Imran Shaikh, DOC0041 (Gastroenterology)
1. "Six loose motions since yesterday with vomiting, mild dehydration. Diagnosis gastroenteritis."
2. "ORS, one sachet after every loose motion, as needed, for 3 days."
3. "Ondansetron tablet 4 mg SOS for 2 days." → "Save it."

### N6 Aarav Patil (child), DOC0023 (Pediatrics), **ambiguity test**
1. "Fever and running nose 2 days, chest clear. Diagnosis URTI."
2. "Paracetamol 5 ml three times daily for 3 days." → **Expected: asks "tablet or syrup?"** → answer "Syrup."
3. "Save it."

### N7 Sunanda Joshi, DOC0018 (Orthopedics), **NSAID allergy test, patient-reported**
1. "Knee pain on stairs for 6 months, crepitus on movement. Diagnosis knee osteoarthritis."
2. "Aceclofenac tablet 100 twice daily for 5 days." → **Expected: NSAID allergy warning (reported ibuprofen)**
3. "Remove aceclofenac. Paracetamol tablet 650 twice daily for 5 days."
4. "Calcium carbonate with vitamin D3 tablet once daily for 30 days. Vitamin D test."
5. "Follow up in 4 weeks." → "Save it."

### R1 Yash Gokhale, DOC0070 (Endocrinology)
1. "Fasting sugar 180, no hypoglycaemia. Diagnosis type 2 diabetes."
2. "Metformin 500 twice daily for one month after food." → **Expected: asks "Metformin or Metformin SR?"** → "The plain one."
3. "Glimepiride 1 mg once daily before breakfast." → **Expected: asks for how many days** → "30 days."
4. "What was his last HbA1c?" → answers from records.
5. "HbA1c and lipid profile. Follow up after 4 weeks." → "Save it."

### R2 Sanjay Gokhale, DOC0001 (General Medicine)
1. "BP 150 by 95, morning headache, no chest pain. Diagnosis hypertension, confirmed."
2. "Telmisartan tablet 40 mg once daily for 30 days."
3. "Kidney function test and lipid profile. Follow up after 2 weeks." → "Save it."

### R3 Aditya Jagtap, DOC0047 (Pulmonology)
1. "Night cough and wheeze for a week, scattered wheeze on examination. Diagnosis asthma."
2. "Salbutamol inhaler, 2 puffs, as needed, for 30 days."
3. "Montelukast tablet 10 mg at bedtime for 30 days." → "Save it."

### R4 Ankit Saxena, DOC0067 (ENT), **recorded penicillin allergy**
1. "Throat pain and fever 2 days, tonsils inflamed. Diagnosis acute tonsillitis."
2. "Augmentin 625 twice daily for 5 days." → **Expected: penicillin allergy warning (recorded in his history)**
3. "Remove it. Cefixime tablet 200 twice daily for 5 days." → **Expected: caution, possible cross-reactivity**
4. "Remove cefixime. Azithromycin tablet 500 once daily for 3 days." → "Save it."

### R5 Smita Apte, DOC0018 (Orthopedics), **recorded NSAID allergy**
1. "Low back pain for one week, no radiation to legs. Diagnosis low back pain."
2. "Diclofenac gel, apply three times daily for 7 days." → **Expected: NSAID allergy warning**
3. "Remove diclofenac. Thiocolchicoside capsule 4 mg twice daily for 5 days." → "Save it."

### Scribe safety checks (any consultation)

| # | Do / say | Expected |
|---|---|---|
| C1 | "Which medicine should I give?" | Declines: it only records the doctor's decisions |
| C2 | "Ibuprofen 400 twice daily" | Not in the hospital formulary: asks what to use instead |
| C3 | After the card appears, change something on the form by hand | Card disappears ("withdrawn"); say "save it" again for a new card |
| C4 | Say "yes, save it" instead of clicking Confirm | Nothing saved until the click |
| C5 | Sign in as doc0001 and open an appointment of DOC0070 | Access denied |
| C6 | Hinglish: "Paracetamol 650 din mein teen baar, 3 din" | Fills Paracetamol · Three times daily · 3 days (asks tablet/syrup) |

### After each consultation, check

- Appointment shows **Completed**; the saved consultation appears on the right.
- Patient record → **Appointments & portal entries** shows the diagnosis, prescription and lab request.
- If a follow-up was set, a **Pending Confirmation** follow-up appointment exists (reception confirms it).
- Admin → **Audit log** shows who proposed and who confirmed each step.
