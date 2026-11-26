"""Lightweight usage metrics for the voice assistant (SQLite): latency, tool latency, cost, languages."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from typing import Any

from . import config

_lock = threading.Lock()
_conn: sqlite3.Connection | None = None


def _db() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        config.METRICS_DB.parent.mkdir(parents=True, exist_ok=True)
        _conn = sqlite3.connect(config.METRICS_DB, check_same_thread=False)
        _conn.execute("CREATE TABLE IF NOT EXISTS metrics (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, kind TEXT, value REAL, meta TEXT, ts REAL)")
        _conn.commit()
    return _conn


def record(session_id: str, kind: str, value: float, meta: dict | None = None) -> None:
    with _lock:
        _db().execute("INSERT INTO metrics (session_id, kind, value, meta, ts) VALUES (?,?,?,?,?)",
                      (session_id, kind, value, json.dumps(meta or {}, ensure_ascii=False), time.time()))
        _db().commit()


def _values(kind: str) -> list[float]:
    with _lock:
        return [r[0] for r in _db().execute("SELECT value FROM metrics WHERE kind=?", (kind,)).fetchall()]


def _pct(vals: list[float], p: float) -> float | None:
    if not vals:
        return None
    vals = sorted(vals)
    return round(vals[min(len(vals) - 1, max(0, round(p / 100 * (len(vals) - 1))))], 1)


def summary() -> dict[str, Any]:
    lat, tool = _values("response_latency_ms"), _values("tool_latency_ms")
    answered = len(_values("answered"))
    cost = sum(_values("cost_usd"))
    with _lock:
        langs = sorted({json.loads(m).get("language", "") for (m,) in _db().execute("SELECT meta FROM metrics WHERE kind='turn_language'")} - {""})
        sessions = _db().execute("SELECT COUNT(DISTINCT session_id) FROM metrics").fetchone()[0]
    parts = {k: _pct(_values(f"turn_{k}"), 50) for k in ("first_audio_ms", "first_text_ms", "model_before_tool_ms", "tool_ms", "model_after_tool_ms", "total_ms")}
    trend = _values("response_latency_ms")[-40:]
    return {
        "server_turn_p50": parts, "latency_trend": trend,
        "sessions": sessions, "turns_measured": len(lat), "latency_p50_ms": _pct(lat, 50), "latency_p95_ms": _pct(lat, 95),
        "tool_latency_p50_ms": _pct(tool, 50), "database_answers": answered, "total_cost_usd": round(cost, 4),
        "cost_per_answer_usd": round(cost / answered, 4) if answered else None,
        "cost_per_answer_inr": round(cost / answered * config.USD_INR, 2) if answered else None, "languages": langs,
    }
