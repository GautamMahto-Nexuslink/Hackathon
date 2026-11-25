"""Hospital information, rules and fee schedule (synthetic). Fees match those used by the billing engine."""
from __future__ import annotations

from . import config
from .catalog_clinical import IMAGING, SURGERIES
from .catalog_labs import TEST_PRICE, TESTS
from .generate_doctors import DOCTORS
from .generate_medical_history import ICU_RATE, NURSING_RATE, WARD
from .util import fmt_inr, write_json

DISCLAIMER = ("SYNTHETIC EXAMPLE DATA. This hospital, its address, contacts, policies and fees are fictional and were generated "
              "for testing a chatbot. They are not real hospital policies, medical advice or financial quotations.")


def _rng(lo, hi):
    return {"min_inr": lo, "max_inr": hi, "display": f"{fmt_inr(lo)} - {fmt_inr(hi)}"}


def build() -> dict:
    depts = {}
    for d in DOCTORS:
        if d["doctor_status"] in ("Active", "On Leave"):
            depts.setdefault(d["department"], []).append(d)
    fees_by_dept = {k: _rng(min(x["consultation_fee"] for x in v if x["consultation_fee"]), max(x["consultation_fee"] for x in v if x["consultation_fee"]))
                    for k, v in depts.items() if any(x["consultation_fee"] for x in v)}
    return {
        "disclaimer": DISCLAIMER,
        "general_information": {
            "hospital_name": config.HOSPITAL_NAME,
            "type": "350-bed multispeciality teaching hospital (synthetic)",
            "address": "Plot 12, Example Health City Road, Baner, Pune, Maharashtra 411045, India (synthetic address)",
            "contact": {"reception": "+91 00200 10000", "appointments": "+91 00200 10001", "emergency_24x7": "+91 00200 10108",
                        "ambulance": "+91 00200 10102", "billing_and_insurance_desk": "+91 00200 10005", "email": "care@aranya-hospital.example.org",
                        "website": "https://aranya-hospital.example.org"},
            "established": 1998,
            "beds": {"total": 350, "general_ward": 180, "semi_private": 60, "private": 40, "icu": 36, "nicu": 14, "hdu": 20},
            "departments": sorted(set(config.DEPARTMENTS)),
            "operating_hours": {"opd": "Monday to Saturday, 09:00-14:00 and 16:00-20:00 (department-wise timings vary; see doctors.csv)",
                                "opd_sunday": "Closed, except paediatric on-call OPD 10:00-13:00",
                                "emergency": "24 hours x 7 days", "pharmacy": "24 hours x 7 days", "laboratory": "24 hours (routine reports 07:00-21:00)",
                                "radiology": "X-ray/USG 24x7; CT 24x7; MRI 07:00-23:00", "billing_counter": "24 hours"},
            "visiting_hours": {"general_ward": "11:00-13:00 and 17:00-19:00 (2 visitors at a time)", "private_room": "10:00-20:00 (1 attendant may stay overnight)",
                               "icu": "12:00-12:30 and 18:00-18:30 (1 visitor at a time, no children under 12)",
                               "maternity_ward": "11:00-13:00 and 17:00-19:00 (husband/mother allowed anytime)",
                               "notes": "Visitor passes are issued at reception. Visiting may be restricted during infection outbreaks."},
            "languages_supported_at_help_desk": ["Marathi", "Hindi", "English", "Tamil", "Telugu", "Bengali", "Kannada", "Gujarati"],
            "operation_theatres": {k: {"name": v["name"], "weekly_allocation": v["allocation"]} for k, v in config.THEATRES.items()},
            "ot_availability_note": "Elective OTs run 08:00-20:00, Monday to Saturday, per the weekly department allocation. OT-5 is closed on Friday "
                                    "for maintenance. OT-E (emergency) operates 24x7; CATH-1 handles primary angioplasty 24x7 for emergencies.",
        },
        "patient_registration": {
            "new_patient_process": ["Visit the registration counter (Ground floor, Gate 1) or register online / via the appointment line.",
                                    "Provide demographic details and a photo ID; a unique Patient ID (format PAT followed by 6 digits) is generated.",
                                    "Pay the one-time registration fee and collect the patient card.",
                                    "Proceed to the OPD counter for token / appointment allocation."],
            "required_documents": ["Government photo ID (Aadhaar card, PAN card, passport, voter ID or driving licence)", "Address proof",
                                   "Insurance card / policy copy and corporate ID (for insured patients)", "Previous medical records and current prescriptions",
                                   "For minors: parent/guardian ID and the child's birth certificate or immunisation card"],
            "patient_id_generation": "Each patient receives one lifelong Patient ID (PATxxxxxx) issued in order of registration. The same ID is used for all OPD visits, admissions, lab and imaging reports. Duplicate registrations are merged by the Medical Records Department.",
            "opd_registration": "OPD tokens are issued from 08:30. Pre-booked appointments get priority. Follow-up patients must carry the patient card.",
            "emergency_registration": "Emergency patients are treated first; registration is completed by a relative or by the emergency desk later. Unknown/unidentified patients are registered as 'Unknown' with a temporary ID that is merged later.",
            "registration_fee": _rng(300, 300),
        },
        "appointment_rules": {
            "booking": "Appointments can be booked by phone (+91 00200 10001), at the OPD counter, or online up to 30 days in advance.",
            "cancellation_policy": "Cancel at least 4 hours before the appointment for a full refund of any prepaid consultation fee. Later cancellations or no-shows are refunded 50%.",
            "rescheduling_policy": "Appointments may be rescheduled free of charge up to twice, subject to doctor availability.",
            "late_arrival_policy": "Patients arriving more than 15 minutes late will be seen after the next scheduled patient or at the end of the session.",
            "walk_in_consultations": "Walk-in patients are accepted on a first-come-first-served basis after booked appointments, subject to the doctor's availability.",
            "follow_up_rule": "A follow-up visit with the same doctor within 7 days is free; after 7 days the follow-up fee (50% of the consultation fee) applies.",
            "senior_citizen_benefit": "Patients aged 60 and above get 10% discount on consultation fees and a priority queue.",
        },
        "fees": {
            "note": "Indicative synthetic fee schedule (2026 price level). Historical invoices reflect lower fees of earlier years (about 6% annual increase).",
            "new_patient_registration": _rng(300, 300),
            "consultation_by_department": fees_by_dept,
            "general_physician_consultation": fees_by_dept.get("General Medicine"),
            "specialist_consultation": _rng(800, 1500),
            "super_specialist_consultation": _rng(1000, 1800),
            "follow_up_consultation": {"display": "50% of the consultation fee (free within 7 days with the same doctor)"},
            "emergency_consultation": _rng(1000, 1000),
            "room_charges_per_day": {"general_ward": _rng(WARD["General ward"], WARD["General ward"]),
                                     "semi_private_room": _rng(WARD["Semi-private room"], WARD["Semi-private room"]),
                                     "private_room": _rng(WARD["Private room"], WARD["Private room"]), "icu": _rng(ICU_RATE, ICU_RATE),
                                     "nicu": _rng(9000, 9000)},
            "nursing_charges_per_day": _rng(NURSING_RATE, NURSING_RATE),
            "laboratory_charges": {TESTS[k][0]: _rng(v, v) for k, v in sorted(TEST_PRICE.items())},
            "imaging_charges": {
                "x_ray": _rng(min(v[5] for v in IMAGING.values() if v[0] == "X-ray"), max(v[5] for v in IMAGING.values() if v[0] == "X-ray")),
                "ultrasound": _rng(min(v[5] for v in IMAGING.values() if v[0] == "Ultrasound"), max(v[5] for v in IMAGING.values() if v[0] == "Ultrasound")),
                "ct_scan": _rng(min(v[5] for v in IMAGING.values() if v[0] == "CT"), max(v[5] for v in IMAGING.values() if v[0] == "CT")),
                "mri": _rng(min(v[5] for v in IMAGING.values() if v[0] == "MRI"), max(v[5] for v in IMAGING.values() if v[0] == "MRI")),
                "mammography": _rng(2500, 2500), "dexa_scan": _rng(2800, 2800), "echocardiography": _rng(2500, 2500),
                "by_study": {v[2]: _rng(v[5], v[5]) for v in IMAGING.values()}},
            "pharmacy": "Medicines are charged at MRP; inpatients are billed per actual consumption (typically ₹1,200 - ₹3,500 per day).",
            "ambulance_charges": {"basic_life_support_within_city": _rng(1500, 2500), "advanced_life_support_within_city": _rng(3500, 5000),
                                  "outstation_per_km": _rng(30, 45)},
            "operation_theatre_charges": {"minor_ot": _rng(5000, 15000), "major_ot": _rng(20000, 90000),
                                          "note": "Approximately 20% of the total package for each surgery."},
            "anaesthesia_charges": {"local_or_topical": _rng(0, 0), "regional_or_spinal": _rng(8000, 25000), "general": _rng(15000, 60000),
                                    "note": "Approximately 15% of the surgery package when general/spinal anaesthesia is used."},
            "surgery_package_charges": {v["name"]: _rng(v["charge"][0], v["charge"][1]) for v in SURGERIES.values()},
        },
        "operation_and_surgery_rules": {
            "how_to_schedule": "After the surgeon advises surgery, the OT coordinator books a slot on the surgeon's operating day in the department's allocated theatre. The booking is confirmed after pre-operative clearance and payment/insurance pre-authorisation.",
            "preoperative_consultation": "A surgeon consultation and a pre-anaesthetic check-up (PAC) are mandatory 2-7 days before elective surgery.",
            "preoperative_investigations": ["Complete blood count", "Blood sugar (and HbA1c for diabetics)", "Kidney function test and electrolytes",
                                            "PT/INR for major surgery", "ECG for patients aged 40 and above", "Chest X-ray where indicated",
                                            "Cardiology / physician fitness for patients with heart, lung or kidney disease"],
            "consent_requirements": "Written informed consent for surgery and anaesthesia is signed by the patient (or legal guardian for minors/incapacitated patients) after explaining risks, benefits and alternatives in the patient's language.",
            "anaesthesia_consultation": "The anaesthesiologist reviews fitness (ASA grade), airway and medications; blood thinners may be stopped as advised.",
            "fasting_rule": "No solid food for 8 hours and clear fluids up to 2 hours before surgery unless instructed otherwise.",
            "operation_scheduling": "Elective lists start at 08:00. Emergency cases take priority and may delay elective lists.",
            "cancellation_policy": "Surgery may be postponed if the patient is medically unfit on the day (e.g. uncontrolled BP or sugar, fever). Patients cancelling less than 24 hours before surgery may forfeit the OT booking charge (₹5,000).",
            "postoperative_monitoring": "All patients are monitored in the post-anaesthesia care unit (recovery room) for at least 1 hour before shifting to the ward.",
            "icu_transfer_conditions": ["Unstable vital signs or need for vasopressors", "Need for mechanical ventilation", "Major cardiac, thoracic or abdominal surgery",
                                        "Significant intra-operative blood loss", "High-risk patients (ASA III-IV)"],
            "discharge_requirements": ["Stable vitals for 24 hours", "Pain controlled on oral medicines", "Tolerating oral diet", "Wound healthy",
                                       "Mobilising as appropriate", "Discharge summary and medications explained", "Bills settled or insurance approval received"],
        },
        "patient_rights_and_responsibilities": {
            "privacy": "Patient information is confidential and shared only with the treating team, or with written consent, or when required by law.",
            "medical_record_access": "Patients can request copies of their records from the Medical Records Department within 72 hours (inpatients) or 7 days (archived), on written request with ID proof. Records are retained for at least 10 years (paediatric and medico-legal records longer).",
            "informed_consent": "Patients have the right to information about their diagnosis, treatment options, risks and costs in a language they understand, and may refuse treatment.",
            "complaint_procedure": ["Speak to the ward in-charge or department head", "Write to the Patient Relations Officer (Ground floor, Room 12) or email grievance@aranya-hospital.example.org",
                                    "Acknowledgement within 24 hours; resolution within 7 working days", "Unresolved complaints are escalated to the Medical Superintendent"],
            "patient_responsibilities": ["Provide complete and accurate medical history", "Follow the treatment plan and hospital rules",
                                         "Respect staff and other patients", "Settle bills on time", "Inform staff about allergies and current medicines"],
            "confidentiality": "Staff are bound by confidentiality agreements. Records of HIV status, mental health and reproductive health have additional access restrictions.",
            "second_opinion": "Patients may seek a second opinion; records will be provided on request.",
        },
        "insurance_and_billing": {
            "empanelled_insurers": ["Suraksha General Health Insurance (Synthetic)", "Aarogya Shield Insurance Co. (Synthetic)", "Bharat Kavach Health (Synthetic)",
                                    "Jeevan Raksha Mediclaim (Synthetic)", "Neelkamal Health Assurance (Synthetic)", "Mahatma Arogya Yojana - State Scheme (Synthetic)"],
            "insurance_verification": "Present the insurance card and photo ID at admission; the TPA desk verifies coverage within 2 hours on working days.",
            "cashless_process": ["Pre-authorisation request sent by the TPA desk at admission (within 24 hours for emergencies)",
                                 "Insurer approves an initial amount; enhancement requested if needed", "Final bill sent to the insurer at discharge",
                                 "Patient pays only non-payable items, deductibles and amounts above the approved limit"],
            "reimbursement_process": "Patient pays the bill, then submits original bills, discharge summary and reports to the insurer within 30 days of discharge.",
            "advance_payment": {"general_ward": _rng(10000, 10000), "private_room": _rng(25000, 25000), "icu": _rng(50000, 50000),
                                "planned_surgery": "50% of the package amount (waived for approved cashless cases)"},
            "final_billing": "An itemised final bill is generated at discharge; discharge processing takes about 2-3 hours (cashless may take up to 4 hours).",
            "refund_policy": "Excess advance is refunded within 7 working days by the original payment mode; cash refunds above ₹20,000 are made by bank transfer.",
            "payment_methods": ["Cash", "Debit/credit card", "UPI", "Net banking", "Insurance (cashless)", "Demand draft"],
            "claim_statuses_explained": {"Approved": "Insurer accepted the claim (minus non-payable items).", "Partially Approved": "Only part of the claim was approved; the rest is payable by the patient.",
                                         "Rejected": "The claim was declined; the patient pays the bill.", "Pending": "The claim is under review by the insurer."},
        },
        "emergency_policies": {
            "emergency_admission_process": ["Triage within 5 minutes of arrival", "Immediate stabilisation without waiting for payment or documents",
                                            "Registration by relative/attendant", "Admission to ward/ICU as decided by the emergency physician and specialist"],
            "triage_levels": {"Red (immediate)": "Life-threatening: cardiac arrest, severe breathing difficulty, major trauma, stroke, shock",
                              "Yellow (urgent, within 30 min)": "Moderate pain, high fever, fractures, persistent vomiting",
                              "Green (non-urgent, within 2 hours)": "Minor injuries, mild fever, rashes"},
            "ambulance_services": "24x7 BLS and ALS ambulances; call +91 00200 10102. Average dispatch time within city: 10-15 minutes.",
            "critical_patient_handling": "Code Blue team responds within 3 minutes. Stroke and heart-attack (STEMI) pathways: CT brain within 25 minutes; door-to-balloon target 90 minutes.",
            "medico_legal_cases": "Road accidents, assaults, poisoning and burns are registered as medico-legal cases and the police are informed as required by law.",
            "emergency_contact": {"emergency_department": "+91 00200 10108", "ambulance": "+91 00200 10102", "poison_information": "+91 00200 10109"},
            "brought_dead_protocol": "A doctor confirms death (ECG), informs the family, and the case is reported to the police where required.",
        },
        "translations": {
            "hi": {"visiting_hours": "जनरल वार्ड: सुबह 11 से 1 और शाम 5 से 7 बजे; आईसीयू: दोपहर 12:00-12:30 और शाम 6:00-6:30 (एक समय में एक व्यक्ति)।",
                   "emergency": "आपातकालीन विभाग 24 घंटे खुला है। एम्बुलेंस के लिए +91 00200 10102 पर कॉल करें।",
                   "registration": "नए मरीज़ का पंजीकरण शुल्क ₹300 है। पहचान पत्र (आधार/पैन) साथ लाएँ।"},
            "mr": {"visiting_hours": "जनरल वॉर्ड: सकाळी 11 ते 1 आणि संध्याकाळी 5 ते 7; आयसीयू: दुपारी 12:00-12:30 आणि संध्याकाळी 6:00-6:30।",
                   "emergency": "आपत्कालीन विभाग 24 तास सुरू असतो. रुग्णवाहिकेसाठी +91 00200 10102 वर फोन करा.",
                   "registration": "नवीन रुग्ण नोंदणी शुल्क ₹300 आहे. ओळखपत्र (आधार/पॅन) सोबत आणा."},
            "ta": {"visiting_hours": "பொது வார்டு: காலை 11 முதல் 1 மணி வரை, மாலை 5 முதல் 7 மணி வரை; ஐசியு: மதியம் 12:00-12:30, மாலை 6:00-6:30.",
                   "emergency": "அவசர சிகிச்சைப் பிரிவு 24 மணி நேரமும் திறந்திருக்கும். ஆம்புலன்ஸுக்கு +91 00200 10102 அழைக்கவும்.",
                   "registration": "புதிய நோயாளி பதிவு கட்டணம் ₹300. அடையாள அட்டை (ஆதார்/பான்) கொண்டு வரவும்."},
        },
    }


def write():
    write_json(build(), "hospital_policies.json", indent=2)
