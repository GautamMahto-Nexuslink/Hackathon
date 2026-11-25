"""Mock enterprise systems backed by SQLite.

* CMMS (computerised maintenance management): assets, work orders, fault log
* Inventory / stores: spare parts, stock per store, reservations
* Knowledge-capture queue: employee-spoken tips awaiting review
* Metrics: per-turn latency and per-session cost, for the ROI dashboard

The shapes mirror what SAP PM / Maximo / a ticketing tool would expose, so the
adapter can be swapped for a real REST connector without touching the agent.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from . import config

IST = timezone(timedelta(hours=5, minutes=30))
_lock = threading.Lock()
_conn: sqlite3.Connection | None = None


def now_iso() -> str:
    return datetime.now(IST).isoformat(timespec="seconds")


def conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        _conn = sqlite3.connect(config.DB_PATH, check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.execute("PRAGMA journal_mode=WAL")
    return _conn


SCHEMA = """
CREATE TABLE IF NOT EXISTS assets (
  asset_id TEXT PRIMARY KEY, name TEXT, type TEXT, plant TEXT, line TEXT,
  status TEXT, criticality TEXT, last_pm TEXT, downtime_cost_inr_per_hr INTEGER
);
CREATE TABLE IF NOT EXISTS parts (
  part_number TEXT, description TEXT, store TEXT, bin TEXT, qty INTEGER,
  reserved INTEGER DEFAULT 0, unit_cost_inr INTEGER, lead_time_days INTEGER,
  alternates TEXT, fits TEXT, PRIMARY KEY (part_number, store)
);
CREATE TABLE IF NOT EXISTS work_orders (
  wo_id TEXT PRIMARY KEY, asset_id TEXT, title TEXT, description TEXT,
  priority TEXT, status TEXT, fault_code TEXT, assigned_to TEXT,
  created_at TEXT, created_via TEXT, language TEXT, citations TEXT, requested_by TEXT
);
CREATE TABLE IF NOT EXISTS faults (
  fault_id TEXT PRIMARY KEY, asset_id TEXT, fault_code TEXT, symptom TEXT,
  severity TEXT, line_stopped INTEGER, logged_at TEXT, logged_via TEXT, reported_by TEXT
);
CREATE TABLE IF NOT EXISTS reservations (
  res_id TEXT PRIMARY KEY, part_number TEXT, store TEXT, qty INTEGER,
  wo_id TEXT, created_at TEXT, status TEXT
);
CREATE TABLE IF NOT EXISTS knowledge_notes (
  note_id TEXT PRIMARY KEY, asset_id TEXT, title TEXT, content TEXT,
  content_en TEXT, language TEXT, tags TEXT, captured_by TEXT,
  created_at TEXT, status TEXT
);
CREATE TABLE IF NOT EXISTS metrics (
  id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, kind TEXT,
  value REAL, meta TEXT, ts REAL
);
CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, session_id TEXT, event TEXT, detail TEXT
);
"""

ASSETS = [
    ("HP-200-02", "200T Hydraulic Press", "hydraulic_press", "Chakan", "Line 2", "running", "A", "2026-10-28", 42000),
    ("HP-200-05", "200T Hydraulic Press", "hydraulic_press", "Chakan", "Line 5", "running", "A", "2026-11-04", 42000),
    ("VMC-850-04", "VMC-850 CNC Vertical Machining Centre", "cnc", "Chakan", "Line 4", "running", "A", "2026-11-10", 28000),
    ("AC-75-01", "75 kW Screw Air Compressor", "compressor", "Chakan", "Utility", "running", "A", "2026-09-30", 65000),
    ("CNV-03", "Assembly Conveyor 3", "conveyor", "Chakan", "Line 3", "running", "B", "2026-11-01", 18000),
    ("WLD-R07", "Robotic MIG Welding Cell 7", "welding_robot", "Hosur", "Line 7", "running", "A", "2026-11-12", 36000),
]

# part_number, description, store, bin, qty, unit_cost, lead_days, alternates, fits
PARTS = [
    ("HF-RT-10", "Hydraulic return-line filter element, 10 micron", "Chakan-Main", "B-12", 0, 3400, 6, "HF-RT-10A", "HP-200"),
    ("HF-RT-10", "Hydraulic return-line filter element, 10 micron", "Hosur-Main", "R-03", 6, 3400, 6, "HF-RT-10A", "HP-200"),
    ("HF-RT-10A", "Return-line filter element, 10 micron (approved alternate, Parker equiv.)", "Chakan-Main", "B-14", 2, 3950, 4, "HF-RT-10", "HP-200"),
    ("SK-HP200-CYL", "Main cylinder seal kit", "Chakan-Main", "C-02", 1, 18500, 21, "", "HP-200"),
    ("FAN-OC-24", "Oil cooler fan motor 24V", "Chakan-Main", "E-07", 3, 7200, 10, "", "HP-200"),
    ("HO-68", "Hydraulic oil ISO VG 68 (20 L)", "Chakan-Main", "L-01", 14, 4100, 3, "", "HP-200"),
    ("BLT-VMC-8M", "Spindle drive belt 8M poly-V", "Chakan-Main", "D-21", 4, 2600, 7, "", "VMC-850"),
    ("COOL-SC-20", "Semi-synthetic coolant concentrate (20 L)", "Chakan-Main", "L-04", 9, 5200, 3, "", "VMC-850"),
    ("ATC-GRP-07", "ATC gripper finger set", "Chakan-Main", "D-09", 0, 9800, 14, "", "VMC-850"),
    ("AF-75", "Compressor intake air filter", "Chakan-Main", "U-02", 5, 2900, 5, "", "AC-75"),
    ("OS-75", "Compressor oil separator element", "Chakan-Main", "U-03", 1, 11200, 12, "", "AC-75"),
    ("CT-WLD-12", "MIG contact tip 1.2 mm (pack of 25)", "Hosur-Main", "W-01", 30, 1450, 2, "", "WLD-R07"),
    ("NZL-WLD-16", "MIG gas nozzle 16 mm", "Hosur-Main", "W-02", 12, 780, 2, "", "WLD-R07"),
    ("LC-SAFE-24", "Safety light curtain emitter/receiver pair", "Chakan-Main", "S-01", 1, 46000, 18, "", "HP-200"),
]

OPEN_WOS = [
    ("WO-26-1187", "AC-75-01", "Quarterly PM - compressor", "Routine 2000-hr service due", "P3", "open", "", "Utility team", "2026-11-20T09:10:00+05:30", "cmms", "en", "[]", "planner"),
    ("WO-26-1193", "VMC-850-04", "Coolant concentration low", "Refractometer reading 4%, target 6-8%", "P3", "in_progress", "COOL-03", "R. Shinde", "2026-11-23T15:40:00+05:30", "cmms", "en", "[]", "operator"),
]

FAULTS = [
    ("FL-26-0911", "HP-200-02", "E-21", "Oil temperature high, 63 C", "medium", 0, "2026-10-24T22:15:00+05:30", "cmms", "night shift"),
    ("FL-26-0956", "VMC-850-04", "SP-1021", "Spindle overload alarm during roughing", "medium", 1, "2026-11-06T11:05:00+05:30", "cmms", "A. Pawar"),
]


def init_db(reset: bool = False) -> None:
    with _lock:
        c = conn()
        if reset:
            for t in ["assets", "parts", "work_orders", "faults", "reservations", "knowledge_notes", "metrics", "audit_log"]:
                c.execute(f"DROP TABLE IF EXISTS {t}")
        c.executescript(SCHEMA)
        if c.execute("SELECT COUNT(*) FROM assets").fetchone()[0] == 0:
            c.executemany("INSERT INTO assets VALUES (?,?,?,?,?,?,?,?,?)", ASSETS)
            c.executemany(
                "INSERT INTO parts (part_number,description,store,bin,qty,unit_cost_inr,lead_time_days,alternates,fits) VALUES (?,?,?,?,?,?,?,?,?)",
                PARTS,
            )
            c.executemany("INSERT INTO work_orders VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", OPEN_WOS)
            c.executemany("INSERT INTO faults VALUES (?,?,?,?,?,?,?,?,?)", FAULTS)
        c.commit()


def _rows(sql: str, args: tuple = ()) -> list[dict[str, Any]]:
    with _lock:
        return [dict(r) for r in conn().execute(sql, args).fetchall()]


def _next_id(table: str, col: str, prefix: str, start: int) -> str:
    rows = _rows(f"SELECT {col} FROM {table} WHERE {col} LIKE ?", (prefix + "%",))
    nums = [int(r[col].rsplit("-", 1)[-1]) for r in rows if r[col].rsplit("-", 1)[-1].isdigit()]
    return f"{prefix}{max(nums + [start]) + 1:04d}"


def audit(session_id: str, event: str, detail: Any) -> None:
    with _lock:
        conn().execute(
            "INSERT INTO audit_log (ts,session_id,event,detail) VALUES (?,?,?,?)",
            (now_iso(), session_id, event, json.dumps(detail, ensure_ascii=False)),
        )
        conn().commit()


# --- Asset / CMMS reads --------------------------------------------------------

def normalise_asset_id(asset_id: str | None) -> str | None:
    """Map spoken forms ('line 2 press', 'HP 200 02', 'vmc 4') to an asset id."""
    if not asset_id:
        return None
    a = asset_id.upper().replace(" ", "-").replace("_", "-")
    ids = [r[0] for r in ASSETS]
    if a in ids:
        return a
    compact = a.replace("-", "")
    for i in ids:
        if i.replace("-", "") == compact:
            return i
    for i in ids:  # tolerant: 'VMC-04', 'HP-02', 'R07'
        head, tail = i.split("-")[0], i.split("-")[-1]
        if compact.startswith(head.replace("-", "")) and compact.endswith(tail.lstrip("0") or "0"):
            return i
    low = asset_id.lower()
    words = {"hydraulic_press": ("press",), "cnc": ("vmc", "cnc"), "compressor": ("compressor",),
             "conveyor": ("conveyor",), "welding_robot": ("robot", "weld")}
    for aid, name, typ, plant, line, *_ in ASSETS:
        if re.search(rf"\b{re.escape(line.lower())}\b", low) and any(w in low for w in words.get(typ, ())):
            return aid
    return None


def get_asset_status(asset_id: str) -> dict[str, Any]:
    aid = normalise_asset_id(asset_id)
    if not aid:
        return {"error": f"Unknown asset '{asset_id}'. Known assets: " + ", ".join(r[0] for r in ASSETS)}
    asset = _rows("SELECT * FROM assets WHERE asset_id=?", (aid,))[0]
    wos = _rows(
        "SELECT wo_id,title,priority,status,assigned_to,created_at FROM work_orders WHERE asset_id=? AND status!='closed' ORDER BY created_at DESC",
        (aid,),
    )
    faults = _rows(
        "SELECT fault_id,fault_code,symptom,severity,logged_at FROM faults WHERE asset_id=? ORDER BY logged_at DESC LIMIT 5",
        (aid,),
    )
    return {"asset": asset, "open_work_orders": wos, "recent_faults": faults}


def check_inventory(part_query: str, store: str | None = None) -> dict[str, Any]:
    q = f"%{part_query.strip()}%"
    rows = _rows(
        "SELECT * FROM parts WHERE part_number LIKE ? OR description LIKE ? OR fits LIKE ? ORDER BY part_number, store",
        (q, q, q),
    )
    if not rows:
        # Fall back to word-level match ("return filter" -> description contains both words)
        words = [w for w in part_query.lower().split() if len(w) > 2]
        allp = _rows("SELECT * FROM parts")
        rows = [r for r in allp if words and all(w in (r["description"] + " " + r["part_number"]).lower() for w in words)]
    if store:
        rows = [r for r in rows if store.lower().split("-")[0] in r["store"].lower()] or rows
    out = []
    alt_numbers: set[str] = set()
    for r in rows:
        avail = r["qty"] - r["reserved"]
        out.append({
            "part_number": r["part_number"], "description": r["description"], "store": r["store"],
            "bin": r["bin"], "on_hand": r["qty"], "reserved": r["reserved"], "available": avail,
            "unit_cost_inr": r["unit_cost_inr"], "lead_time_days": r["lead_time_days"],
        })
        if avail <= 0 and r["alternates"]:
            alt_numbers.update(a for a in r["alternates"].split(",") if a)
    alts = []
    for a in alt_numbers - {r["part_number"] for r in rows}:
        for r in _rows("SELECT * FROM parts WHERE part_number=?", (a,)):
            alts.append({"part_number": r["part_number"], "description": r["description"], "store": r["store"],
                         "bin": r["bin"], "available": r["qty"] - r["reserved"]})
    if not out:
        return {"found": False, "message": f"No part matching '{part_query}' in stores."}
    return {"found": True, "items": out, "approved_alternates_in_stock": alts}


def list_state() -> dict[str, Any]:
    return {
        "work_orders": _rows("SELECT * FROM work_orders ORDER BY created_at DESC"),
        "faults": _rows("SELECT * FROM faults ORDER BY logged_at DESC"),
        "reservations": _rows("SELECT * FROM reservations ORDER BY created_at DESC"),
        "parts": _rows("SELECT part_number,description,store,bin,qty,reserved FROM parts ORDER BY part_number,store"),
        "knowledge_notes": _rows("SELECT * FROM knowledge_notes ORDER BY created_at DESC"),
        "assets": _rows("SELECT * FROM assets"),
    }


# --- Writes (only ever called after confirmation) ------------------------------

def create_work_order(f: dict[str, Any], session_id: str) -> dict[str, Any]:
    aid = normalise_asset_id(f.get("asset_id")) or f.get("asset_id")
    wo_id = _next_id("work_orders", "wo_id", "WO-26-", 1200)
    rec = (
        wo_id, aid, f.get("title", ""), f.get("description", ""), f.get("priority", "P2"), "open",
        f.get("fault_code", ""), f.get("assigned_to") or "Maintenance - shift team", now_iso(), "voice",
        f.get("language", ""), json.dumps(f.get("citations", []), ensure_ascii=False), f.get("requested_by", "technician"),
    )
    with _lock:
        conn().execute("INSERT INTO work_orders VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", rec)
        conn().commit()
    audit(session_id, "work_order_created", {"wo_id": wo_id, **f})
    return {"wo_id": wo_id, "asset_id": aid, "status": "open", "priority": rec[4], "assigned_to": rec[7]}


def log_fault(f: dict[str, Any], session_id: str) -> dict[str, Any]:
    aid = normalise_asset_id(f.get("asset_id")) or f.get("asset_id")
    fid = _next_id("faults", "fault_id", "FL-26-", 1000)
    with _lock:
        conn().execute(
            "INSERT INTO faults VALUES (?,?,?,?,?,?,?,?,?)",
            (fid, aid, f.get("fault_code", ""), f.get("symptom", ""), f.get("severity", "medium"),
             1 if f.get("line_stopped") else 0, now_iso(), "voice", f.get("reported_by", "technician")),
        )
        if f.get("line_stopped"):
            conn().execute("UPDATE assets SET status='down' WHERE asset_id=?", (aid,))
        conn().commit()
    audit(session_id, "fault_logged", {"fault_id": fid, **f})
    return {"fault_id": fid, "asset_id": aid}


def reserve_part(f: dict[str, Any], session_id: str) -> dict[str, Any]:
    pn, qty = f["part_number"], int(f.get("qty", 1))
    rows = _rows("SELECT * FROM parts WHERE part_number=? ORDER BY (qty-reserved) DESC", (pn,))
    if f.get("store"):
        rows = [r for r in rows if f["store"].lower().split("-")[0] in r["store"].lower()] or rows
    if not rows:
        return {"error": f"Part {pn} not found"}
    r = rows[0]
    if r["qty"] - r["reserved"] < qty:
        return {"error": f"Only {r['qty'] - r['reserved']} of {pn} available in {r['store']}"}
    res_id = _next_id("reservations", "res_id", "RS-26-", 500)
    with _lock:
        conn().execute("UPDATE parts SET reserved=reserved+? WHERE part_number=? AND store=?", (qty, pn, r["store"]))
        conn().execute(
            "INSERT INTO reservations VALUES (?,?,?,?,?,?,?)",
            (res_id, pn, r["store"], qty, f.get("wo_id", ""), now_iso(), "reserved"),
        )
        conn().commit()
    audit(session_id, "part_reserved", {"res_id": res_id, **f})
    return {"res_id": res_id, "part_number": pn, "qty": qty, "store": r["store"], "bin": r["bin"]}


def save_knowledge_note(f: dict[str, Any], session_id: str) -> dict[str, Any]:
    nid = _next_id("knowledge_notes", "note_id", "KN-26-", 100)
    aid = normalise_asset_id(f.get("asset_id")) or f.get("asset_id") or ""
    with _lock:
        conn().execute(
            "INSERT INTO knowledge_notes VALUES (?,?,?,?,?,?,?,?,?,?)",
            (nid, aid, f.get("title", ""), f.get("content", ""), f.get("content_en", ""), f.get("language", ""),
             json.dumps(f.get("tags", []), ensure_ascii=False), f.get("captured_by", "technician"), now_iso(), "pending_review"),
        )
        conn().commit()
    audit(session_id, "knowledge_captured", {"note_id": nid, **f})
    return {"note_id": nid, "status": "pending_review", "asset_id": aid}


# --- Metrics -------------------------------------------------------------------

def record_metric(session_id: str, kind: str, value: float, meta: dict | None = None) -> None:
    with _lock:
        conn().execute(
            "INSERT INTO metrics (session_id,kind,value,meta,ts) VALUES (?,?,?,?,?)",
            (session_id, kind, value, json.dumps(meta or {}, ensure_ascii=False), time.time()),
        )
        conn().commit()


def _pct(vals: list[float], p: float) -> float | None:
    if not vals:
        return None
    vals = sorted(vals)
    k = min(len(vals) - 1, max(0, round(p / 100 * (len(vals) - 1))))
    return round(vals[k], 1)


def metrics_summary() -> dict[str, Any]:
    def vals(kind: str) -> list[float]:
        return [r["value"] for r in _rows("SELECT value FROM metrics WHERE kind=?", (kind,))]

    lat, tool_lat = vals("response_latency_ms"), vals("tool_latency_ms")
    cost = sum(vals("cost_usd"))
    answered = len(vals("grounded_answer"))
    actions = len(vals("action_executed"))
    proposed = len(vals("action_proposed"))
    resolved = answered + actions
    return {
        "turns_measured": len(lat),
        "latency_p50_ms": _pct(lat, 50), "latency_p95_ms": _pct(lat, 95),
        "tool_latency_p50_ms": _pct(tool_lat, 50),
        "grounded_answers": answered, "actions_proposed": proposed, "actions_executed": actions,
        "action_completion_rate": round(actions / proposed, 2) if proposed else None,
        "total_cost_usd": round(cost, 4),
        "cost_per_resolved_query_usd": round(cost / resolved, 4) if resolved else None,
        "cost_per_resolved_query_inr": round(cost / resolved * config.USD_INR, 2) if resolved else None,
        "languages": sorted({json.loads(r["meta"]).get("language", "") for r in _rows("SELECT meta FROM metrics WHERE kind='turn_language'")} - {""}),
    }
