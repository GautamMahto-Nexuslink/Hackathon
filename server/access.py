"""Patient-record access policy.

Super Admin: every patient.
Doctor: only patients with a treating relationship -
  * the doctor is the patient's registered primary doctor, or
  * the doctor has an encounter with the patient in the hospital records (medical_history), or
  * the patient has an appointment with the doctor in the portal (any status except Cancelled).
Receptionist: no clinical records; identity/contact details and appointment history only.
"""
from __future__ import annotations

from fastapi import HTTPException

from . import auth, store
from .hospital import q1


def appointment_patients(doctor_id: str) -> list[str]:
    return [r["patient_id"] for r in store.rows("SELECT DISTINCT patient_id FROM appointments WHERE doctor_id=? AND status != 'Cancelled'", (doctor_id,))]


def doctor_clause(doctor_id: str, alias: str = "") -> tuple[str, list]:
    """SQL condition on patient_index restricting rows to the doctor's authorised patients."""
    col = f"{alias}." if alias else ""
    appts = appointment_patients(doctor_id)
    sql = (f"({col}primary_doctor_id = ? OR {col}user_id IN (SELECT user_id FROM medical_history WHERE doctor_id = ?)"
           + (f" OR {col}user_id IN ({','.join('?' * len(appts))})" if appts else "") + ")")
    return sql, [doctor_id, doctor_id, *appts]


def doctor_can_see(doctor_id: str, pid: str) -> bool:
    if not doctor_id:
        return False
    if q1("SELECT 1 FROM patient_index WHERE user_id=? AND primary_doctor_id=?", (pid, doctor_id)):
        return True
    if q1("SELECT 1 FROM medical_history WHERE user_id=? AND doctor_id=? LIMIT 1", (pid, doctor_id)):
        return True
    return bool(store.scalar("SELECT 1 FROM appointments WHERE patient_id=? AND doctor_id=? AND status != 'Cancelled' LIMIT 1", (pid, doctor_id)))


def can_view_clinical(user: dict, pid: str) -> bool:
    if auth.has(user, "patients.view_all"):
        return True
    if user["role"] == "doctor" and auth.has(user, "patients.view_authorized"):
        return doctor_can_see(user.get("doctor_id") or "", pid)
    return False


def require_clinical(user: dict, pid: str) -> None:
    if not can_view_clinical(user, pid):
        store.audit("patient.view_clinical", "denied", {"patient_id": pid}, user=user, domain="security", target_id=pid)
        raise HTTPException(403, "You are not authorised to view this patient's medical records.")
