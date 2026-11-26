"""Operational state database (data/app_state.db).

The synthetic dataset (data/knowledge/*.csv -> data/hospital.db) holds the hospital's historical records.
Everything the running application creates lives here instead, so it is never lost when hospital.db is
rebuilt from the CSVs:
  users, sessions, password-reset requests        (authentication / RBAC)
  pending_actions, audit_log                     (confirm-before-write workflow)
  appointments, doctor_availability, doctor_leaves (scheduling)
  consultations                                  (clinical entries made by doctors in the portal)
  patient_intake                                 (patient-reported details captured at registration)
  notifications, settings
Newly registered patients are the exception: they are appended to patient_index.csv (and hospital.db)
so that every existing screen, analytics query and chatbot tool sees them.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from typing import Any, Iterator

from . import config

STATE_DB = config.DATA_DIR / "app_state.db"
LOCK = threading.RLock()            # serialises writes to app_state.db

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS users (
        user_id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE, email TEXT COLLATE NOCASE, full_name TEXT, mobile TEXT,
        role TEXT NOT NULL, doctor_id TEXT, status TEXT NOT NULL, email_verified INTEGER DEFAULT 0, password_hash TEXT NOT NULL,
        must_change_password INTEGER DEFAULT 0, extra_permissions TEXT DEFAULT '[]', failed_attempts INTEGER DEFAULT 0, locked_until REAL DEFAULT 0,
        registration TEXT DEFAULT '{}', created_at TEXT, created_by TEXT, approved_by TEXT, approved_at TEXT, last_login_at TEXT,
        password_changed_at TEXT, demo_account INTEGER DEFAULT 0)""",
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_users_email ON users(email) WHERE email IS NOT NULL AND email != ''",
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_users_doctor ON users(doctor_id) WHERE doctor_id IS NOT NULL AND doctor_id != ''",
    """CREATE TABLE IF NOT EXISTS sessions (token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL, created_at REAL, last_seen REAL, expires_at REAL,
        ip TEXT, user_agent TEXT)""",
    """CREATE TABLE IF NOT EXISTS password_resets (reset_id TEXT PRIMARY KEY, user_id TEXT, requested_at TEXT, status TEXT, handled_by TEXT,
        handled_at TEXT)""",
    """CREATE TABLE IF NOT EXISTS pending_actions (action_id TEXT PRIMARY KEY, kind TEXT, doctor_id TEXT, payload TEXT, before TEXT,
        preview TEXT, created_at REAL, expires_at REAL, status TEXT, origin TEXT, session_id TEXT, result TEXT, executed_at REAL)""",
    """CREATE TABLE IF NOT EXISTS audit_log (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, action_id TEXT, operation TEXT,
        doctor_id TEXT, origin TEXT, session_id TEXT, result TEXT, details TEXT)""",
    """CREATE TABLE IF NOT EXISTS appointments (
        appointment_id TEXT PRIMARY KEY, patient_id TEXT NOT NULL, patient_name TEXT, doctor_id TEXT NOT NULL, doctor_name TEXT, department TEXT,
        appt_date TEXT NOT NULL, appt_time TEXT NOT NULL, duration_min INTEGER, appointment_type TEXT, reason TEXT,
        previous_diagnosis_code TEXT, previous_diagnosis TEXT, booking_source TEXT, status TEXT NOT NULL, created_by TEXT, created_by_role TEXT,
        created_at TEXT, confirmed_at TEXT, updated_at TEXT, rescheduled_from TEXT, reschedule_count INTEGER DEFAULT 0,
        review_flag INTEGER DEFAULT 0, review_reason TEXT, allocation_reason TEXT, arrived_at TEXT, completed_at TEXT, notes TEXT)""",
    "CREATE INDEX IF NOT EXISTS ix_appt_doc ON appointments(doctor_id, appt_date)",
    "CREATE INDEX IF NOT EXISTS ix_appt_pat ON appointments(patient_id)",
    "CREATE INDEX IF NOT EXISTS ix_appt_date ON appointments(appt_date, status)",
    # one active booking per doctor and start time; cancelled / rescheduled / no-show rows free the slot
    """CREATE UNIQUE INDEX IF NOT EXISTS ux_appt_slot ON appointments(doctor_id, appt_date, appt_time)
        WHERE status IN ('Pending Confirmation','Confirmed','Patient Arrived','In Consultation','Completed')""",
    """CREATE TABLE IF NOT EXISTS doctor_availability (doctor_id TEXT PRIMARY KEY, working_days TEXT, start_time TEXT, end_time TEXT,
        evening TEXT, break_start TEXT, break_end TEXT, slot_minutes INTEGER, accepting INTEGER DEFAULT 1, note TEXT, updated_at TEXT, updated_by TEXT)""",
    """CREATE TABLE IF NOT EXISTS doctor_leaves (leave_id TEXT PRIMARY KEY, doctor_id TEXT, date_from TEXT, date_to TEXT, reason TEXT,
        status TEXT, created_at TEXT, created_by TEXT)""",
    "CREATE INDEX IF NOT EXISTS ix_leave_doc ON doctor_leaves(doctor_id, date_from)",
    """CREATE TABLE IF NOT EXISTS consultations (consultation_id TEXT PRIMARY KEY, appointment_id TEXT, patient_id TEXT, doctor_id TEXT,
        created_at TEXT, notes TEXT, diagnoses TEXT, prescriptions TEXT, lab_requests TEXT, referral TEXT, follow_up_appointment_id TEXT,
        created_by TEXT)""",
    "CREATE INDEX IF NOT EXISTS ix_consult_pat ON consultations(patient_id)",
    """CREATE TABLE IF NOT EXISTS patient_intake (patient_id TEXT PRIMARY KEY, address_line TEXT, reported TEXT, registered_by TEXT,
        registered_at TEXT, source TEXT)""",
    """CREATE TABLE IF NOT EXISTS notifications (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, kind TEXT, title TEXT, detail TEXT,
        link TEXT, created_at TEXT, read_at TEXT)""",
    "CREATE INDEX IF NOT EXISTS ix_notif_user ON notifications(user_id, read_at)",
    "CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)",
]
# columns added to tables that existed before the multi-user release
MIGRATIONS = {
    "pending_actions": {"user_id": "TEXT", "username": "TEXT", "role": "TEXT", "domain": "TEXT DEFAULT 'doctor'", "target_id": "TEXT"},
    "audit_log": {"user_id": "TEXT", "username": "TEXT", "role": "TEXT", "domain": "TEXT DEFAULT 'doctor'", "target_id": "TEXT"},
}
DEFAULT_SETTINGS = {
    "slot_minutes": "15",                 # default consultation slot length
    "booking_window_days": "30",          # hospital policy: online booking up to 30 days in advance
    "max_reschedules": "2",               # hospital policy: rescheduling free of charge up to twice
    "receptionist_can_cancel": "1",
    "pending_action_ttl_seconds": "600",
}
_ready = False


def connect() -> sqlite3.Connection:
    c = sqlite3.connect(STATE_DB, timeout=15, check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c


def init() -> None:
    global _ready
    if _ready:
        return
    with LOCK:
        c = connect()
        c.execute("PRAGMA journal_mode=WAL")
        for s in SCHEMA:
            c.execute(s)
        for table, cols in MIGRATIONS.items():
            have = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
            for col, typ in cols.items():
                if col not in have:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
        for k, v in DEFAULT_SETTINGS.items():
            c.execute("INSERT OR IGNORE INTO settings VALUES (?,?)", (k, v))
        c.commit()
        c.close()
    _ready = True


@contextmanager
def tx() -> Iterator[sqlite3.Connection]:
    """Write transaction (BEGIN IMMEDIATE) under the process-wide lock; commits on success, rolls back on error."""
    init()
    with LOCK:
        c = connect()
        try:
            c.execute("BEGIN IMMEDIATE")
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise
        finally:
            c.close()


def rows(sql: str, args: tuple | list = ()) -> list[dict]:
    init()
    c = connect()
    try:
        return [dict(r) for r in c.execute(sql, tuple(args)).fetchall()]
    finally:
        c.close()


def row(sql: str, args: tuple | list = ()) -> dict | None:
    r = rows(sql, args)
    return r[0] if r else None


def scalar(sql: str, args: tuple | list = ()):
    init()
    c = connect()
    try:
        r = c.execute(sql, tuple(args)).fetchone()
        return r[0] if r else None
    finally:
        c.close()


def execute(sql: str, args: tuple | list = ()) -> int:
    with tx() as c:
        return c.execute(sql, tuple(args)).rowcount


def setting(key: str, default: Any = None) -> str:
    v = scalar("SELECT value FROM settings WHERE key=?", (key,))
    return v if v is not None else (DEFAULT_SETTINGS.get(key, default))


def setting_int(key: str) -> int:
    try:
        return int(setting(key))
    except (TypeError, ValueError):
        return int(DEFAULT_SETTINGS[key])


def now_str() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def next_id(c: sqlite3.Connection, table: str, col: str, prefix: str, width: int) -> str:
    n = c.execute(f"SELECT MAX(CAST(substr({col}, {len(prefix) + 1}) AS INTEGER)) FROM {table} WHERE {col} LIKE ?", (prefix + "%",)).fetchone()[0] or 0
    return f"{prefix}{n + 1:0{width}d}"


# ---------------------------------------------------------------- audit + notifications
def audit(operation: str, result: str, details: Any = None, *, user: dict | None = None, action_id: str = "", domain: str = "",
          target_id: str = "", origin: str = "ui", session_id: str = "", c: sqlite3.Connection | None = None) -> None:
    args = (now_str(), action_id, operation, target_id if domain == "doctor" else "", origin, session_id or "", result,
            json.dumps(details or {}, ensure_ascii=False, default=str), (user or {}).get("user_id", ""), (user or {}).get("username", ""),
            (user or {}).get("role", ""), domain, target_id)
    sql = ("INSERT INTO audit_log (ts, action_id, operation, doctor_id, origin, session_id, result, details, user_id, username, role, domain, target_id) "
           "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)")
    if c is not None:
        c.execute(sql, args)
    else:
        with tx() as cc:
            cc.execute(sql, args)


def audit_entries(limit: int = 100, user_id: str | None = None, domain: str | None = None) -> list[dict]:
    w, a = [], []
    if user_id:
        w.append("user_id=?")
        a.append(user_id)
    if domain:
        w.append("domain=?")
        a.append(domain)
    out = rows(f"SELECT * FROM audit_log {'WHERE ' + ' AND '.join(w) if w else ''} ORDER BY id DESC LIMIT ?", a + [limit])
    for r in out:
        try:
            r["details"] = json.loads(r["details"] or "{}")
        except json.JSONDecodeError:
            r["details"] = {}
    return out


def notify(user_ids: list[str], kind: str, title: str, detail: str = "", link: str = "", c: sqlite3.Connection | None = None) -> None:
    ids = [u for u in dict.fromkeys(user_ids) if u]
    if not ids:
        return
    vals = [(u, kind, title, detail, link, now_str()) for u in ids]
    sql = "INSERT INTO notifications (user_id, kind, title, detail, link, created_at) VALUES (?,?,?,?,?,?)"
    if c is not None:
        c.executemany(sql, vals)
    else:
        with tx() as cc:
            cc.executemany(sql, vals)


def users_with_role(role: str, c: sqlite3.Connection | None = None) -> list[str]:
    sql, a = "SELECT user_id FROM users WHERE role=? AND status='active'", (role,)
    if c is not None:
        return [r[0] for r in c.execute(sql, a)]
    return [r["user_id"] for r in rows(sql, a)]


def user_for_doctor(doctor_id: str, c: sqlite3.Connection | None = None) -> str | None:
    sql, a = "SELECT user_id FROM users WHERE doctor_id=? AND status IN ('active','pending_approval')", (doctor_id,)
    if c is not None:
        r = c.execute(sql, a).fetchone()
        return r[0] if r else None
    r = row(sql, a)
    return r["user_id"] if r else None
