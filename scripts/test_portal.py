"""End-to-end tests for roles, RBAC, registration, allocation, scheduling and the confirm-before-write workflow.

Runs against an ISOLATED SANDBOX: a temporary data directory whose knowledge/ files are symlinks to the real
dataset (writes replace the symlink, never the original file) plus a copy of hospital.db and a fresh app_state.db.
The real data/ directory is checked byte-for-byte before and after.

Usage:  uv run python scripts/test_portal.py [--keep]
"""
from __future__ import annotations

import hashlib
import os
import shutil
import sys
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REAL = ROOT / "data"


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def make_sandbox() -> Path:
    sb = Path(tempfile.mkdtemp(prefix="aarogya-test-"))
    (sb / "knowledge").mkdir()
    for f in (REAL / "knowledge").iterdir():
        (sb / "knowledge" / f.name).symlink_to(f)
    if not (REAL / "hospital.db").exists():
        sys.exit("data/hospital.db missing - start the server once (or run: uv run python -m server.hospital --build).")
    shutil.copy2(REAL / "hospital.db", sb / "hospital.db")
    return sb


SANDBOX = make_sandbox()
os.environ["AAROGYA_DATA_DIR"] = str(SANDBOX)
os.environ.pop("METRICS_DB", None)
sys.path.insert(0, str(ROOT))
REAL_HASHES = {p.name: _sha(p) for p in (REAL / "knowledge").glob("*.csv")}

from fastapi.testclient import TestClient  # noqa: E402

from server import auth, config, hospital, store  # noqa: E402
from server.app import app  # noqa: E402

H = {"X-Requested-With": "aarogya-dashboard"}
RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    RESULTS.append((name, bool(ok), detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  -- {detail}" if detail and not ok else ""))
    return bool(ok)


def client() -> TestClient:
    return TestClient(app)


def login(c: TestClient, u: str, p: str) -> dict:
    r = c.post("/api/auth/login", json={"username": u, "password": p}, headers=H)
    return r.json() | {"_status": r.status_code}


def confirm(c: TestClient, aid: str) -> dict:
    r = c.post(f"/api/actions/{aid}/confirm", headers=H)
    return r.json() | {"_status": r.status_code}


def propose_ok(name: str, r) -> str | None:
    j = r.json()
    check(name, r.status_code == 200 and j.get("ok") and j.get("action_id"), str(j)[:300])
    return j.get("action_id")


def next_workday(doctor_id: str, start: date | None = None) -> date:
    from server import scheduling
    d = start or date.today() + timedelta(days=1)
    for _ in range(14):
        if scheduling.day_slots(doctor_id, d)["working"]:
            return d
        d += timedelta(days=1)
    raise RuntimeError("no working day")


def main() -> int:
    from server import scheduling
    admin, rec, doc, doc2, pub = client(), client(), client(), client(), client()
    with admin:
        while not hospital.status()["ready"]:
            time.sleep(1)
        auth.seed()
        # ------------------------------------------------------------ authentication
        check("Unauthenticated API is rejected", admin.get("/api/patients").status_code == 401)
        check("Wrong password rejected with generic message", login(admin, "admin", "wrong")["_status"] == 401)
        j = login(admin, "admin", config.INITIAL_ADMIN_PASSWORD)
        check("Super Admin login (admin / initial password)", j.get("ok") and j["user"]["role"] == "admin", str(j))
        check("Password stored hashed (scrypt), not plaintext", store.row("SELECT password_hash FROM users WHERE username='admin'")["password_hash"].startswith("scrypt$"))
        check("Login without CSRF header rejected", admin.post("/api/auth/login", json={"username": "admin", "password": "x"}).status_code == 403)
        # ------------------------------------------------------------ super admin
        check("Admin dashboard", admin.get("/api/dashboard/overview").status_code == 200)
        check("Admin analytics", admin.get("/api/analytics/visits").status_code == 200)
        check("Admin sees all patients", admin.get("/api/patients", params={"page_size": 1}).json()["total"] >= 10000)
        aid = propose_ok("Admin proposes new doctor", admin.post("/api/doctors", json={
            "doctor_name": "Kavya Iyer", "specialization": "Dermatologist", "department": "Dermatology", "qualification": "MBBS, MD (Dermatology)",
            "experience_years": 6, "consultation_fee": 700, "availability_days": "Mon-Fri", "consultation_start_time": "10:00",
            "consultation_end_time": "13:00"}, headers=H))
        check("Doctor not created before confirmation", not hospital.q("SELECT 1 FROM doctors WHERE doctor_name='Dr. Kavya Iyer'"))
        r = confirm(admin, aid)
        new_doc = r.get("result", {}).get("doctor_id")
        check("Admin confirms -> doctor created", r.get("ok") and new_doc, str(r))
        aid = propose_ok("Admin proposes doctor update", admin.put(f"/api/doctors/{new_doc}", json={"consultation_fee": 900}, headers=H))
        check("Doctor update executed", confirm(admin, aid).get("ok") and hospital.q1("SELECT consultation_fee FROM doctors WHERE doctor_id=?", (new_doc,)) == "900")
        # receptionist account
        aid = propose_ok("Admin proposes receptionist account", admin.post("/api/users", json={"role": "receptionist", "full_name": "Priya Nair", "username": "priya.nair",
                                                                                                 "mobile": "9822012345"}, headers=H))
        r = confirm(admin, aid)
        temp_pw = r.get("result", {}).get("temporary_password")
        check("Receptionist created with one-time temporary password", r.get("ok") and temp_pw, str(r))
        check("Audit log records the actions with user", any(a["operation"] == "user.create" and a["username"] == "admin" for a in admin.get("/api/audit").json()["items"]))
        # ------------------------------------------------------------ doctor self-registration + approval
        bad = pub.post("/api/auth/register-doctor", json={"full_name": "Anil Mehra", "email": "anil@yahoo.com", "mobile": "98200", "password": "abc",
                                                           "confirm_password": "abd"}, headers=H).json()
        check("Doctor registration validation (non-Gmail, mobile, weak password, missing fields)",
              not bad["ok"] and {"email", "mobile", "password", "specialization"} <= set(bad["errors"]), str(bad)[:300])
        reg = {"full_name": "Anil Mehra", "email": "anil.mehra.test@gmail.com", "mobile": "9820011223", "specialization": "Consultant Physician (Internal Medicine)",
               "department": "General Medicine", "qualification": "MBBS, MD", "experience_years": 9, "registration_number": "MMC-2015-12345",
               "consultation_fee": 650, "availability_days": "Mon, Wed, Fri", "consultation_start_time": "09:00", "consultation_end_time": "12:00",
               "emergency_availability": "No", "password": "Mehra2026x", "confirm_password": "Mehra2026x"}
        j = pub.post("/api/auth/register-doctor", json=reg, headers=H).json()
        check("Doctor registration preview (nothing saved yet)", j.get("ok") and j.get("claim") and not auth.find_user("anil.mehra.test@gmail.com"), str(j)[:200])
        check("Registration confirm with wrong claim rejected", not pub.post("/api/auth/register-doctor/confirm", json={"action_id": j["action_id"], "claim": "x"}, headers=H).json()["ok"])
        r = pub.post("/api/auth/register-doctor/confirm", json={"action_id": j["action_id"], "claim": j["claim"]}, headers=H).json()
        check("Doctor registration saved as pending approval", r.get("ok") and auth.find_user("anil.mehra.test@gmail.com")["status"] == "pending_approval", str(r))
        dupe = pub.post("/api/auth/register-doctor", json=reg, headers=H).json()
        check("Duplicate Gmail registration rejected", not dupe["ok"] and "email" in dupe["errors"])
        check("Pending doctor can sign in", login(pub, "anil.mehra.test@gmail.com", "Mehra2026x").get("ok"))
        check("Pending doctor cannot access patient data", pub.get("/api/patients").status_code == 403)
        check("Pending doctor cannot access appointments", pub.get("/api/appointments").status_code == 403)
        uid = auth.find_user("anil.mehra.test@gmail.com")["user_id"]
        aid = propose_ok("Admin proposes approval", admin.post(f"/api/users/{uid}/approval", json={"decision": "approve"}, headers=H))
        r = confirm(admin, aid)
        check("Approval creates doctor record and activates account", r.get("ok") and auth.get_user(uid)["status"] == "active" and auth.get_user(uid)["doctor_id"], str(r))
        check("Approved doctor reaches own dashboard", pub.get("/api/home/doctor").status_code == 200)
        # ------------------------------------------------------------ doctor demo login + forced password change
        j = login(doc, "doc0070@example.com", config.DEFAULT_DOCTOR_PASSWORD)
        check("Doctor demo login with initial password", j.get("ok") and j["user"]["must_change_password"], str(j)[:200])
        check("Data blocked until the default password is changed", doc.get("/api/appointments").status_code == 403)
        weak = doc.post("/api/auth/change-password", json={"current_password": "12345", "new_password": "12345"}, headers=H).json()
        check("Weak / default new password refused", not weak["ok"])
        check("Password change", doc.post("/api/auth/change-password", json={"current_password": "12345", "new_password": "Shreyas2026"}, headers=H).json()["ok"])
        check("Doctor sees own dashboard", doc.get("/api/home/doctor").status_code == 200)
        # receptionist first login
        j = login(rec, "priya.nair", temp_pw)
        check("Receptionist login with temporary password", j.get("ok") and j["user"]["must_change_password"])
        check("Receptionist password change", rec.post("/api/auth/change-password", json={"current_password": temp_pw, "new_password": "Reception2026"}, headers=H).json()["ok"])
        # lockout
        for _ in range(5):
            login(pub.__class__(app), "priya.nair", "bad-password")
        check("Account locks after 5 failed logins (even the right password is refused)", "Too many failed attempts" in login(client(), "priya.nair", "Reception2026").get("error", ""))
        store.execute("UPDATE users SET locked_until=0, failed_attempts=0 WHERE username='priya.nair'")
        # ------------------------------------------------------------ receptionist: identify / verify
        p13 = hospital.q("SELECT * FROM patient_index WHERE user_id='PAT000013'")[0]
        r = rec.post("/api/registration/identify", json={"mobile": p13["phone_number"]}, headers=H).json()
        check("Identify by mobile returns masked identity only", r["ok"] and any(m["patient_id"] == "PAT000013" for m in r["matches"]) and "•" in r["matches"][0]["phone"]
              and "date_of_birth" not in r["matches"][0], str(r)[:200])
        r = rec.post("/api/registration/identify", json={"name": "Mrunal Chavan"}, headers=H).json()
        check("Same-name search lists all matches, none auto-selected", r["ok"] and len(r["matches"]) >= 2 and "Do not pick" in r["message"], str(r)[:200])
        r = rec.post("/api/registration/verify", json={"patient_id": "PAT000013", "date_of_birth": "1900-01-01"}, headers=H).json()
        check("Verification with wrong DOB fails", r.get("verified") is False)
        r = rec.post("/api/registration/verify", json={"patient_id": "PAT000013", "date_of_birth": p13["date_of_birth"]}, headers=H).json()
        check("Verification with correct DOB returns booking context", r.get("verified") and r["previous_conditions"], str(r)[:200])
        # ------------------------------------------------------------ receptionist restrictions
        check("Receptionist blocked from lab records", rec.get("/api/patients/PAT000013/records/labs").status_code == 403)
        check("Receptionist blocked from timeline", rec.get("/api/patients/PAT000013/timeline").status_code == 403)
        prof = rec.get("/api/patients/PAT000013").json()
        check("Receptionist gets basic profile only", prof.get("restricted") and "conditions" not in prof)
        check("Receptionist blocked from analytics", rec.get("/api/analytics/visits").status_code == 403)
        check("Receptionist cannot add doctors", rec.post("/api/doctors", json={"doctor_name": "X Y"}, headers=H).status_code == 403)
        check("Receptionist cannot manage users", rec.get("/api/users").status_code == 403)
        check("Receptionist patient list has no clinical columns", "primary_doctor" not in rec.get("/api/patients", params={"page_size": 1}).json()["rows"][0])
        # ------------------------------------------------------------ registration validation
        r = rec.post("/api/registration", json={"fields": {"first_name": "Rahul"}}, headers=H).json()
        check("Registration with missing required fields refused", not r["ok"] and len(r["missing_fields"]) >= 4, str(r)[:200])
        r = rec.post("/api/registration", json={"fields": {"full_name": "Rahul Patel", "date_of_birth": "15 August 1998", "gender": "Male",
                                                            "phone_number": "12345", "city": "Ahmedabad", "state": "Gujarat"}}, headers=H).json()
        check("Invalid mobile number refused", not r["ok"] and "phone_number" in r["errors"])
        r = rec.post("/api/registration", json={"fields": {"full_name": "Rahul Patel", "date_of_birth": "2030-01-01", "gender": "Male",
                                                            "phone_number": "9876543210", "city": "Ahmedabad", "state": "Gujarat"}}, headers=H).json()
        check("Future date of birth refused", not r["ok"] and "date_of_birth" in r["errors"])
        r = rec.post("/api/registration", json={"fields": {"first_name": p13["first_name"], "last_name": p13["last_name"], "date_of_birth": p13["date_of_birth"],
                                                            "gender": p13["gender"], "phone_number": "9876500000", "city": "Pune", "state": "Maharashtra"}}, headers=H).json()
        check("Duplicate patient (same name + DOB) blocked", not r["ok"] and r.get("duplicate"), str(r)[:200])
        # ------------------------------------------------------------ Scenario C: new patient + allocation + registration
        rec_alloc = rec.post("/api/allocation/recommend", json={"reason": "I have been experiencing chest discomfort", "date_of_birth": "1998-08-15",
                                                                 "preferred_date": (date.today() + timedelta(days=1)).isoformat(), "preferred_time": "10:30"}, headers=H).json()
        check("New patient: chest discomfort -> Cardiology for assessment", rec_alloc.get("department") == "Cardiology" and rec_alloc.get("recommendation"), str(rec_alloc)[:300])
        sel = rec_alloc["recommendation"]
        fields = {"full_name": "Rahul Patel", "date_of_birth": "15 August 1998", "gender": "Male", "phone_number": "9876543210", "city": "Ahmedabad",
                  "state": "Gujarat", "allergies": "Penicillin (reported)", "known_conditions": "None"}
        before_n = hospital.q1("SELECT COUNT(*) FROM patient_index")
        r = rec.post("/api/registration", json={"fields": fields, "appointment": {"doctor_id": sel["doctor"]["doctor_id"], "appt_date": sel["date"], "appt_time": sel["time"],
                                                                                   "reason": "Chest discomfort", "allocation_reason": rec_alloc["reason"]}}, headers=H).json()
        check("Registration + appointment preview, no patient ID yet", r.get("ok") and "PAT" not in (r.get("summary") or "") and hospital.q1("SELECT COUNT(*) FROM patient_index") == before_n, str(r)[:300])
        r = confirm(rec, r["action_id"])
        new_pid = r.get("result", {}).get("patient_id")
        check("Confirm Registration -> patient ID generated, appointment created", r.get("ok") and new_pid and r["result"]["appointment_id"], str(r))
        check("New patient written to patient_index.csv (sandbox)", new_pid and new_pid in (SANDBOX / "knowledge" / "patient_index.csv").read_text())
        check("Patient-reported allergy stored as unverified intake", (admin.get(f"/api/patients/{new_pid}").json().get("intake") or {}).get("verified") is False)
        doc_user = store.user_for_doctor(sel["doctor"]["doctor_id"])
        check("Assigned doctor notified on dashboard", bool(store.row("SELECT 1 FROM notifications WHERE user_id=? AND title LIKE 'New appointment%'", (doc_user,))))
        r = rec.post("/api/registration", json={"fields": fields}, headers=H).json()
        check("Registering the same person again is blocked", not r["ok"] and r.get("duplicate"))
        # receptionist contact update / forbidden field
        aid = propose_ok("Receptionist proposes contact update", rec.put(f"/api/patients/{new_pid}", json={"city": "Vadodara"}, headers=H))
        check("Contact update executed after confirmation", confirm(rec, aid).get("ok") and hospital.q1("SELECT city FROM patient_index WHERE user_id=?", (new_pid,)) == "Vadodara")
        check("Receptionist cannot change name / DOB", rec.put(f"/api/patients/{new_pid}", json={"first_name": "Raj"}, headers=H).status_code == 403)
        # ------------------------------------------------------------ Scenario A: existing patient, same condition -> previous doctor
        d70_day = next_workday("DOC0070")
        a = rec.post("/api/allocation/recommend", json={"patient_id": "PAT000013", "reason": "diabetes follow-up", "preferred_date": d70_day.isoformat()}, headers=H).json()
        check("Follow-up for diabetes -> previous treating doctor DOC0070", a.get("visit_type") == "Follow-up" and a["recommendation"]["doctor"]["doctor_id"] == "DOC0070",
              f"{a.get('visit_type')} {a.get('recommendation')} {a.get('reason')}")
        rec_a = a
        # Scenario B: existing patient, new complaint
        b = rec.post("/api/allocation/recommend", json={"patient_id": "PAT000013", "reason": "chest discomfort while walking", "preferred_date": d70_day.isoformat()}, headers=H).json()
        check("Diabetic patient with chest discomfort -> Cardiology, not the diabetes doctor", b.get("department") == "Cardiology" and b["recommendation"]["doctor"]["doctor_id"] != "DOC0070",
              str(b.get("recommendation"))[:200])
        # book scenario A
        r = rec.post("/api/appointments", json={"patient_id": "PAT000013", "doctor_id": "DOC0070", "appt_date": rec_a["recommendation"]["date"],
                                                "appt_time": rec_a["recommendation"]["time"], "reason": "Diabetes follow-up", "appointment_type": "Follow-up",
                                                "previous_diagnosis_code": (rec_a.get("matched_condition") or {}).get("code", "")}, headers=H)
        aid = propose_ok("Receptionist proposes follow-up booking", r)
        r = confirm(rec, aid)
        appt_a = r.get("result", {}).get("appointment_id")
        check("Booking confirmed", r.get("ok") and appt_a, str(r))
        # Scenario: conflicting appointment / double booking
        r = rec.post("/api/appointments", json={"patient_id": "PAT000035", "doctor_id": "DOC0070", "appt_date": rec_a["recommendation"]["date"],
                                                "appt_time": rec_a["recommendation"]["time"], "reason": "Check-up"}, headers=H).json()
        check("Same slot cannot be booked twice", not r["ok"] and "booked" in str(r["errors"]).lower(), str(r))
        slot2 = next(s["time"] for s in scheduling.day_slots("DOC0070", d70_day)["slots"] if s["available"])
        p1 = rec.post("/api/appointments", json={"patient_id": "PAT000035", "doctor_id": "DOC0070", "appt_date": d70_day.isoformat(), "appt_time": slot2, "reason": "Check-up"}, headers=H).json()
        p2 = admin.post("/api/appointments", json={"patient_id": "PAT000050", "doctor_id": "DOC0070", "appt_date": d70_day.isoformat(), "appt_time": slot2, "reason": "Check-up"}, headers=H).json()
        r1, r2 = confirm(rec, p1["action_id"]), confirm(admin, p2["action_id"])
        check("Race: second confirmation of the same slot fails", r1.get("ok") and not r2.get("ok"), f"{r1} | {r2}")
        # Scenario: previous doctor unavailable (leave) -> another endocrinologist
        aid = propose_ok("Doctor proposes leave on a booked day", doc.post("/api/availability/DOC0070/leave", json={"date_from": d70_day.isoformat(), "date_to": d70_day.isoformat(),
                                                                                                                     "reason": "Conference"}, headers=H))
        r = confirm(doc, aid)
        check("Leave saved; booked appointments flagged, not deleted", r.get("ok") and r["result"]["flagged_appointments"] >= 1
              and store.row("SELECT status, review_flag FROM appointments WHERE appointment_id=?", (appt_a,)) == {"status": "Confirmed", "review_flag": 1}, str(r))
        a = rec.post("/api/allocation/recommend", json={"patient_id": "PAT000013", "reason": "diabetes follow-up", "preferred_date": d70_day.isoformat()}, headers=H).json()
        check("Previous doctor on leave -> other qualified endocrinologist, reason explained",
              a["recommendation"] and a["recommendation"]["doctor"]["doctor_id"] != "DOC0070" and a["recommendation"]["doctor"]["department"] == "Endocrinology"
              and "previous doctor" in a["reason"].lower(), f"{a.get('recommendation')} {a.get('reason')} {a.get('steps')}")
        check("Doctor on leave cannot be booked", not rec.post("/api/appointments", json={"patient_id": "PAT000035", "doctor_id": "DOC0070", "appt_date": d70_day.isoformat(),
                                                                                          "appt_time": "11:30", "reason": "x"}, headers=H).json()["ok"])
        # Scenario D: no doctor available in a department
        derm = [d["doctor_id"] for d in hospital.q("SELECT doctor_id FROM doctors WHERE department='Dermatology' AND doctor_status='Active'")]
        for did in derm:
            r = admin.post(f"/api/availability/{did}/leave", json={"date_from": date.today().isoformat(), "date_to": (date.today() + timedelta(days=20)).isoformat(),
                                                                   "reason": "Test closure"}, headers=H).json()
            confirm(admin, r["action_id"])
        a = rec.post("/api/allocation/recommend", json={"reason": "skin rash and itching", "date_of_birth": "1990-01-01"}, headers=H).json()
        check("No suitable doctor -> no slot, manual escalation", a["department"] == "Dermatology" and a["status"] == "manual" and not a["recommendation"], str(a)[:200])
        # Emergency
        a = rec.post("/api/allocation/recommend", json={"reason": "Mujhe saans nahi aa rahi, severe breathing difficulty"}, headers=H).json()
        check("Emergency phrase -> emergency protocol, no OPD slot", a["status"] == "emergency" and "recommendation" not in a and a["contacts"])
        r = rec.post("/api/appointments", json={"patient_id": "PAT000035", "doctor_id": "DOC0010", "appt_date": next_workday("DOC0010").isoformat(), "appt_time": "09:00",
                                                "reason": "severe chest pain with sweating"}, headers=H).json()
        check("Booking with emergency reason refused", not r["ok"] and r.get("emergency"))
        # invalid doctor / date / slot
        check("Invalid doctor ID refused", "doctor_id" in rec.post("/api/appointments", json={"patient_id": "PAT000035", "doctor_id": "DOC9999", "appt_date": "2026-12-01",
                                                                                                "appt_time": "10:00", "reason": "x"}, headers=H).json()["errors"])
        check("Past appointment date refused", "slot" in rec.post("/api/appointments", json={"patient_id": "PAT000035", "doctor_id": "DOC0010", "appt_date": "2020-01-01",
                                                                                              "appt_time": "10:00", "reason": "x"}, headers=H).json()["errors"])
        check("Time outside OPD hours refused", "slot" in rec.post("/api/appointments", json={"patient_id": "PAT000035", "doctor_id": "DOC0010",
                                                                                                "appt_date": next_workday("DOC0010").isoformat(), "appt_time": "23:00", "reason": "x"}, headers=H).json()["errors"])
        # ------------------------------------------------------------ reschedule + cancel + arrival + consultation
        # a fresh booking with DOC0071 (Endocrinology) for today/tomorrow
        dday = next_workday("DOC0071", date.today())
        free = [s["time"] for s in scheduling.day_slots("DOC0071", dday)["slots"] if s["available"]]
        aid = rec.post("/api/appointments", json={"patient_id": "PAT000057", "doctor_id": "DOC0071", "appt_date": dday.isoformat(), "appt_time": free[0],
                                                  "reason": "Sugar control review"}, headers=H).json()["action_id"]
        appt_b = confirm(rec, aid)["result"]["appointment_id"]
        r = rec.post(f"/api/appointments/{appt_b}/reschedule", json={"appt_date": dday.isoformat(), "appt_time": free[1]}, headers=H)
        aid = propose_ok("Receptionist proposes reschedule", r)
        r = confirm(rec, aid)
        appt_b2 = r.get("result", {}).get("appointment_id")
        check("Reschedule keeps history (old = Rescheduled, new ID)", r.get("ok") and scheduling.get_appointment(appt_b)["status"] == "Rescheduled"
              and scheduling.get_appointment(appt_b2)["rescheduled_from"] == appt_b, str(r))
        check("Receptionist cannot reassign to another doctor", rec.post(f"/api/appointments/{appt_b2}/reschedule", json={"appt_date": dday.isoformat(), "appt_time": free[2],
                                                                                                                         "doctor_id": "DOC0072"}, headers=H).status_code == 403)
        aid = propose_ok("Receptionist proposes arrival", rec.post(f"/api/appointments/{appt_b2}/status", json={"status": "Patient Arrived"}, headers=H))
        check("Arrival confirmed", confirm(rec, aid).get("ok") and scheduling.get_appointment(appt_b2)["status"] == "Patient Arrived")
        check("Receptionist cannot complete a consultation", rec.post(f"/api/appointments/{appt_b2}/status", json={"status": "Completed"}, headers=H).status_code == 403)
        check("Receptionist cannot write clinical notes", rec.post(f"/api/appointments/{appt_b2}/consultation", json={"notes": "x"}, headers=H).status_code == 403)
        # doctor DOC0070 cannot touch DOC0071's appointment / patient
        check("Doctor blocked from another doctor's appointment", doc.get(f"/api/appointments/{appt_b2}").status_code == 403)
        check("Doctor blocked from another doctor's consultation", doc.post(f"/api/appointments/{appt_b2}/consultation", json={"notes": "x"}, headers=H).status_code == 403)
        other = hospital.q("""SELECT user_id FROM patient_index p WHERE primary_doctor_id != 'DOC0070' AND NOT EXISTS
                              (SELECT 1 FROM medical_history m WHERE m.user_id=p.user_id AND m.doctor_id='DOC0070') LIMIT 1""")[0]["user_id"]
        check("Doctor blocked from unrelated patient's records", doc.get(f"/api/patients/{other}/records/labs").status_code == 403
              and doc.get(f"/api/patients/{other}").status_code == 403, other)
        check("Doctor can open own patient's history", doc.get("/api/patients/PAT000013/records/labs").status_code == 200)
        lst = doc.get("/api/patients", params={"page_size": 5}).json()
        check("Doctor patient list is scoped", lst["scope"] == "authorised" and 0 < lst["total"] < 10000, str(lst["total"]))
        check("Doctor sees only own appointments", all(x["doctor_id"] == "DOC0070" for x in doc.get("/api/appointments").json()["rows"]))
        check("Doctor blocked from hospital analytics", doc.get("/api/analytics/finance").status_code == 403)
        # consultation by the treating doctor (DOC0071): log in as doc0071
        doc71 = client()
        login(doc71, "doc0071@example.com", config.DEFAULT_DOCTOR_PASSWORD)
        doc71.post("/api/auth/change-password", json={"current_password": config.DEFAULT_DOCTOR_PASSWORD, "new_password": "Ashutosh2026"}, headers=H)
        cat = doc71.get("/api/clinical/catalogues").json()
        med = next(m["name"] for m in cat["medications"] if "metformin" in m["name"].lower())
        lab = next(t["name"] for t in cat["lab_tests"] if "hba1c" in t["name"].lower() or "glycated" in t["name"].lower())
        bad = doc71.post(f"/api/appointments/{appt_b2}/consultation", json={"diagnoses": [{"code": "ZZZ.9"}], "prescriptions": [{"medication_name": "Unobtainium"}]}, headers=H).json()
        check("Invalid diagnosis code / unknown medicine refused", not bad["ok"] and any(k.startswith("diagnoses") for k in bad["errors"]) and any(k.startswith("prescriptions") for k in bad["errors"]))
        fu_day = next_workday("DOC0071", dday + timedelta(days=7))
        fu_t = next(s["time"] for s in scheduling.day_slots("DOC0071", fu_day)["slots"] if s["available"])
        r = doc71.post(f"/api/appointments/{appt_b2}/consultation", json={
            "notes": "Sugar control reviewed. Diet counselling given.", "diagnoses": [{"code": "E11.9"}],
            "prescriptions": [{"medication_name": med, "dosage": "1 tablet", "frequency": "Twice daily", "duration_days": 30}],
            "lab_requests": [{"test_name": lab, "urgency": "Routine"}], "follow_up": {"appt_date": fu_day.isoformat(), "appt_time": fu_t}, "complete": True}, headers=H)
        aid = propose_ok("Doctor proposes consultation (diagnosis, prescription, lab, follow-up)", r)
        r = confirm(doc71, aid)
        check("Consultation saved, appointment completed, follow-up pending confirmation",
              r.get("ok") and scheduling.get_appointment(appt_b2)["status"] == "Completed"
              and scheduling.get_appointment(r["result"]["follow_up_appointment_id"])["status"] == "Pending Confirmation", str(r))
        check("Consultation visible in patient record", any(cn["appointment_id"] == appt_b2 for cn in doc71.get("/api/patients/PAT000057").json()["portal_consultations"]))
        # availability change
        r = doc71.put("/api/availability/DOC0071", json={"break_start": "11:00", "break_end": "11:30"}, headers=H)
        aid = propose_ok("Doctor proposes break time", r)
        check("Availability updated after confirmation", confirm(doc71, aid).get("ok") and scheduling.availability("DOC0071")["break_start"] == "11:00")
        check("Doctor cannot change another doctor's availability", doc71.put("/api/availability/DOC0070", json={"slot_minutes": 30}, headers=H).status_code == 403)
        # cancellation
        cday = next_workday("DOC0072", date.today() + timedelta(days=2))
        ct = next(s["time"] for s in scheduling.day_slots("DOC0072", cday)["slots"] if s["available"])
        appt_c = confirm(rec, rec.post("/api/appointments", json={"patient_id": "PAT000058", "doctor_id": "DOC0072", "appt_date": cday.isoformat(), "appt_time": ct,
                                                                  "reason": "Thyroid review"}, headers=H).json()["action_id"])["result"]["appointment_id"]
        aid = rec.post(f"/api/appointments/{appt_c}/status", json={"status": "Cancelled", "note": "Patient request"}, headers=H).json()["action_id"]
        check("Cancellation after confirmation; slot freed", confirm(rec, aid).get("ok") and scheduling.slot_check("DOC0072", cday, ct) is None)
        # ------------------------------------------------------------ confirmation-system edge cases
        r = rec.post("/api/appointments", json={"patient_id": "PAT000058", "doctor_id": "DOC0072", "appt_date": cday.isoformat(), "appt_time": ct, "reason": "Thyroid"}, headers=H).json()
        check("User cancels a pending action", rec.post(f"/api/actions/{r['action_id']}/cancel", headers=H).json()["ok"] and not confirm(rec, r["action_id"]).get("ok"))
        r = rec.post("/api/appointments", json={"patient_id": "PAT000058", "doctor_id": "DOC0072", "appt_date": cday.isoformat(), "appt_time": ct, "reason": "Thyroid"}, headers=H).json()
        store.execute("UPDATE pending_actions SET expires_at=? WHERE action_id=?", (time.time() - 1, r["action_id"]))
        check("Expired confirmation refused", "expired" in confirm(rec, r["action_id"]).get("error", ""))
        r = rec.post("/api/appointments", json={"patient_id": "PAT000058", "doctor_id": "DOC0072", "appt_date": cday.isoformat(), "appt_time": ct, "reason": "Thyroid"}, headers=H).json()
        check("Unauthorised user cannot confirm someone else's action", confirm(doc71, r["action_id"])["_status"] == 403)
        r1, r2 = confirm(rec, r["action_id"]), confirm(rec, r["action_id"])
        n = store.scalar("SELECT COUNT(*) FROM appointments WHERE patient_id='PAT000058' AND appt_date=? AND appt_time=? AND status='Confirmed'", (cday.isoformat(), ct))
        check("Duplicate confirmation executes only once", r1.get("ok") and r2.get("already_executed") and n == 1, f"{r1} {r2} n={n}")
        dup_doc = admin.post("/api/users", json={"role": "doctor", "doctor_id": "DOC0070", "email": "someone@gmail.com"}, headers=H).json()
        check("Second login for the same doctor refused", not dup_doc["ok"] and "doctor_id" in dup_doc["errors"])
        # ------------------------------------------------------------ assistant tool scoping (no LLM needed)
        drow = auth.find_user("doc0070@example.com")
        check("Doctor assistant: run_sql not available", "error" in hospital.run("run_sql", {"query": "SELECT 1"}, "", drow))
        check("Doctor assistant: other doctor's patient denied", "denied" in hospital.run("patient_summary", {"patient_id": other}, "", drow).get("error", "").lower())
        check("Doctor assistant: own patient allowed", "error" not in hospital.run("patient_summary", {"patient_id": "PAT000013"}, "", drow))
        from server import reg_assist
        check("Registration assistant has no SQL / data-dump tools", not ({"run_sql", "patient_details", "hospital_analytics"} & reg_assist.TOOL_NAMES))
        rrow = auth.find_user("priya.nair")
        dr = reg_assist.RegistrationDraft(rrow)
        ev: list = []
        out = reg_assist.run("update_registration_form", {"full_name": "Sunita Rao", "date_of_birth": "1985-03-02", "gender": "Female", "phone_number": "9123456780",
                                                          "city": "Pune", "state": "Maharashtra"}, dr, ev.append)
        check("Voice tool fills the form (form_update event)", not out["missing_required"] and ev and ev[-1]["type"] == "form_update" and ev[-1]["fields"]["last_name"] == "Rao", str(out))
        note = reg_assist.apply_form_patch(dr, {"city": "Mumbai"})
        check("Form edit syncs back to the assistant", dr.fields["city"] == "Mumbai" and "Mumbai" in note)
        out = reg_assist.run("recommend_doctor", {"reason": "fever and body ache"}, dr, ev.append)
        out = reg_assist.run("prepare_confirmation", {}, dr, ev.append)
        dr2 = reg_assist.RegistrationDraft(rrow)
        reg_assist.run("verify_patient", {"patient_id": "PAT000013", "date_of_birth": p13["date_of_birth"]}, dr2, ev.append)
        reg_assist.run("update_registration_form", {"full_name": "Sneha Joshi", "gender": "Female"}, dr2, ev.append)
        check("Voice: a different person's name starts a fresh new-patient draft (no carry-over)",
              dr2.patient_type == "new" and dr2.existing is None and dr2.fields.get("first_name") == "Sneha" and ev[-1].get("switched"))
        check("Voice flow prepares a confirm card, saves nothing", out.get("ok") and out.get("action_id") and not hospital.q("SELECT 1 FROM patient_index WHERE first_name='Sunita' AND last_name='Rao' AND date_of_birth='1985-03-02'"), str(out)[:200])
        # ------------------------------------------------------------ AI consultation scribe (no LLM needed: tools, draft, permissions)
        import json as _json
        from server import actions, consult_assist as ca
        check("Scribe resolves abbreviations safely (URTI is not Urticaria)", ca.resolve("diagnosis", "URTI")["match"]["code"] == "J06.9"
              and ca.resolve("diagnosis", "type 2 diabetes")["match"]["code"] == "E11.9")
        check("Scribe never guesses between formulary forms", "candidates" in ca.resolve("medicine", "paracetamol 650")
              and ca.resolve("medicine", "dolo 650")["match"]["name"] == "Paracetamol tablet" and ca.resolve("medicine", "ibuprofen") == {"candidates": []})
        from server.clinical import _allergy_match
        check("Allergy check covers drug classes (penicillin -> amoxicillin, NSAID -> aceclofenac) without false sulfa alarms",
              bool(_allergy_match("Penicillin", {"amoxicillin + clavulanate tablet"})) and bool(_allergy_match("NSAIDs (ibuprofen, diclofenac)", {"aceclofenac tablet"}))
              and not _allergy_match("Sulfonamides (sulfa drugs)", {"ferrous sulphate tablet", "ferrous sulphate"}) and not _allergy_match("Penicillin", {"paracetamol tablet"}))
        check("Fever with headache routes to General Medicine, plain headache to Neurology",
              scheduling.classify_reason("fever with body ache and headache")["department"] == "General Medicine"
              and scheduling.classify_reason("headache and dizziness")["department"] == "Neurology")
        check("Scribe has no SQL / data-dump tools", not ({"run_sql", "patient_details", "hospital_analytics", "find_patients"} & ca.TOOL_NAMES))
        sday = next_workday("DOC0071", date.today() + timedelta(days=1))
        sfree = [s["time"] for s in scheduling.day_slots("DOC0071", sday)["slots"] if s["available"]]
        appt_s = confirm(rec, rec.post("/api/appointments", json={"patient_id": "PAT000057", "doctor_id": "DOC0071", "appt_date": sday.isoformat(), "appt_time": sfree[0],
                                                                  "reason": "Review"}, headers=H).json()["action_id"])["result"]["appointment_id"]
        d71 = auth.find_user("doc0071@example.com")

        def denied(u, appt):
            try:
                ca.ConsultationDraft(u, "S-t", appt)
                return False
            except PermissionError:
                return True
        check("Scribe refuses a patient who has not arrived", denied(d71, appt_s))
        confirm(rec, rec.post(f"/api/appointments/{appt_s}/status", json={"status": "Patient Arrived"}, headers=H).json()["action_id"])
        check("Scribe refuses another doctor's appointment", denied(drow, appt_s))
        with rec.websocket_connect("/ws") as ws:
            ws.send_text(_json.dumps({"mode": "consultation", "appointment_id": appt_s}))
            check("Receptionist cannot open the consultation scribe", ws.receive_json()["type"] == "error")
        with doc.websocket_connect("/ws") as ws:
            ws.send_text(_json.dumps({"mode": "consultation", "appointment_id": appt_s}))
            check("Doctor cannot open the scribe on another doctor's appointment", "another doctor" in ws.receive_json().get("message", ""))
        sd = ca.ConsultationDraft(d71, "S-t", appt_s)
        ev = []
        before_n = store.scalar("SELECT COUNT(*) FROM consultations")
        out = ca.run("update_consultation", {"notes_append": "Sugars high.", "add_diagnoses": [{"diagnosis": "T2DM"}],
                                             "add_prescriptions": [{"medicine": "Metformin tablet", "frequency": "BD"}], "add_lab_tests": [{"test": "HbA1c"}]}, sd, ev.append)
        check("Scribe fills the form (consult_form event) and asks for the missing duration",
              ev[-1]["type"] == "consult_form" and ev[-1]["state"]["diagnoses"][0]["code"] == "E11.9" and ev[-1]["state"]["prescriptions"][0]["frequency"] == "Twice daily"
              and any("duration" in m for m in out["still_missing"]), str(out)[:200])
        check("Scribe will not prepare with missing prescription details", not ca.run("prepare_consultation", {}, sd, ev.append).get("ok"))
        ca.run("update_consultation", {"update_prescription": {"medicine": "metformin", "duration_days": "1 month"}}, sd, ev.append)
        out = ca.run("prepare_consultation", {}, sd, ev.append)
        card1 = out.get("action_id")
        check("Scribe prepares a confirm card and saves nothing", out.get("ok") and store.scalar("SELECT COUNT(*) FROM consultations") == before_n, str(out)[:200])
        note = ca.apply_patch(sd, {**sd.state(), "notes": "Sugars high. Diet advice given."})
        check("Doctor's form edit syncs to the scribe and withdraws the stale card",
              "Diet advice" in sd.notes and "withdrawn" in note and actions.get(card1)["status"] == "cancelled")
        out = ca.run("prepare_consultation", {}, sd, ev.append)
        r = confirm(doc71, out["action_id"])
        check("Scribe entry saved only by the doctor's Confirm", r.get("ok") and store.scalar("SELECT COUNT(*) FROM consultations") == before_n + 1
              and scheduling.get_appointment(appt_s)["status"] == "Completed", str(r)[:200])
    # ------------------------------------------------------------ real dataset untouched
    after = {p.name: _sha(p) for p in (REAL / "knowledge").glob("*.csv")}
    check("Real dataset files unchanged by the tests", after == REAL_HASHES)
    bad = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(bad)}/{len(RESULTS)} checks passed. Sandbox: {SANDBOX}")
    if "--keep" not in sys.argv:
        shutil.rmtree(SANDBOX, ignore_errors=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
