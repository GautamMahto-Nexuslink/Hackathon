"""Surgeries and the operation-theatre timetable.

Slots are allocated globally so that no surgeon, anaesthesiologist or theatre is
double-booked. Elective cases go to the department's allocated theatre on the
surgeon's operating day; emergencies use the Emergency OT (OT-E) or the cath lab.
"""
from __future__ import annotations

from datetime import date, timedelta

from . import config
from .catalog_clinical import SURGERIES
from .generate_doctors import DOCTORS, employed
from .util import WEEKDAYS, Counter, rng_for, wd, write_csv

SURG: list[dict] = []          # filled by the journey engine (one per operation)
CANDIDATES: list[dict] = []    # patients who had an indication but no operation (for cancelled / future bookings)
SCHEDULE: list[list] = []
_sid = Counter("SRG", 7)
_osid = Counter("OTS", 7)

SURG_COLS = ["surgery_id", "user_id", "encounter_id", "admission_id", "surgery_date", "surgery_name", "surgery_category", "reason_for_surgery",
             "surgeon_id", "anesthesiologist_id", "operation_theatre_id", "start_time", "end_time", "operation_duration", "anesthesia_type", "priority",
             "preoperative_assessment", "postoperative_notes", "complications", "recovery_status", "discharge_date", "schedule_id"]
SCHED_COLS = ["schedule_id", "doctor_id", "doctor_name", "specialization", "operation_date", "operation_start_time", "operation_end_time",
              "operation_type", "operation_theatre_id", "schedule_status", "priority", "record_type", "user_id", "surgery_id",
              "anesthesiologist_id", "remarks"]

_doc_busy: dict = {}
_ot_busy: dict = {}


def new_surgery_id() -> str:
    return _sid.next()


def _free(busy: dict, key, s: int, e: int) -> bool:
    return all(e <= a or s >= b for a, b in busy.get(key, []))


def _book(busy: dict, key, s: int, e: int):
    busy.setdefault(key, []).append((s, e))


def _hm(m: int) -> str:
    m = max(0, min(m, 24 * 60 - 1))
    return f"{m // 60:02d}:{m % 60:02d}"


def _mins(t: str) -> int:
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def _theatres_for(dept: str, d: date) -> list[str]:
    return [t for t, v in config.THEATRES.items() if t != "OT-E" and v["allocation"].get(wd(d)) == dept]


def _anesthetists(d: date):
    return [x for x in DOCTORS if x["department"] == "Anesthesiology" and employed(x, d)]


def _place(doc: dict, d: date, dur: int, emergency: bool, theatres: list[str], rng, start_hint: int | None = None):
    """Find (start, theatre, anaesthetist) with no overlap; returns minutes from midnight."""
    turnover = 30
    if emergency:
        lo, hi = (start_hint if start_hint is not None else rng.randint(0, 22 * 60)), 24 * 60 - 1
    else:
        lo, hi = _mins(doc["operation_start_time"] or "08:00"), _mins(doc["operation_end_time"] or "15:00") + 180
    for s in range(lo, hi - dur, 15):
        e = s + dur + turnover
        if not _free(_doc_busy, (doc["doctor_id"], d), s, e):
            continue
        for t in theatres:
            if _free(_ot_busy, (t, d), s, e):
                return s, t
    # overflow (very rare): next free slot after midnight boundary is not allowed, so search whole day
    for s in range(0, 24 * 60 - dur - 1, 15):
        e = s + dur + turnover
        if _free(_doc_busy, (doc["doctor_id"], d), s, e):
            for t in theatres + ["OT-E"]:
                if _free(_ot_busy, (t, d), s, e):
                    return s, t
    return None, None


def _pick_anesth(d: date, s: int, e: int, rng) -> str:
    cands = [a for a in _anesthetists(d) if _free(_doc_busy, (a["doctor_id"], d), s, e)]
    if not cands:
        return ""
    a = rng.choice(cands)
    _book(_doc_busy, (a["doctor_id"], d), s, e)
    return a["doctor_id"]


def allocate() -> None:
    """Assign theatre, times and anaesthetist to every recorded surgery; build the historical timetable."""
    rng = rng_for("ot:allocate")
    docs = {d["doctor_id"]: d for d in DOCTORS}
    SURG.sort(key=lambda x: (x["surgery_date"], not x["emergency"]))
    for s in SURG:
        doc = docs[s["surgeon_id"]]
        d = s["surgery_date"]
        spec = SURGERIES[s["key"]]
        dur = s["duration"]
        if s["key"] == "ptca":
            theatres = ["CATH-1"]
        elif s["emergency"]:
            theatres = ["OT-E"] + _theatres_for(doc["department"], d)
        else:
            theatres = _theatres_for(doc["department"], d) or ["OT-E"]
        start, theatre = _place(doc, d, dur, s["emergency"], theatres, rng, s.get("start_hint"))
        if start is None:  # practically unreachable; keep record consistent by moving one day later
            d = d + timedelta(days=1)
            s["surgery_date"] = d
            start, theatre = _place(doc, d, dur, True, ["OT-E"], rng)
        end = start + dur
        _book(_doc_busy, (doc["doctor_id"], d), start, end + 30)
        _book(_ot_busy, (theatre, d), start, end + 30)
        local = "local" in spec["anes"].lower() or "topical" in spec["anes"].lower()
        an = "" if local else _pick_anesth(d, start, end + 30, rng)
        sched_id = _osid.next()
        s.update(start=_hm(start), end=_hm(end), theatre=theatre, anesthesiologist_id=an, schedule_id=sched_id)
        SCHEDULE.append([sched_id, doc["doctor_id"], doc["doctor_name"], doc["specialization"], d.isoformat(), _hm(start), _hm(end),
                         spec["name"], theatre, "Completed", "Emergency" if s["emergency"] else "Elective", "Historical", s["user_id"],
                         s["surgery_id"], an, ""])
        # a share of elective operations were rescheduled from an earlier booking
        if not s["emergency"] and rng.random() < 0.06:
            od = d - timedelta(days=7 * rng.randint(1, 2))
            if od >= s.get("not_before", od) and od < d and doc["doctor_id"] and employed(doc, od):
                st, th = _place(doc, od, dur, False, _theatres_for(doc["department"], od) or ["OT-E"], rng)
                if st is not None:
                    _book(_doc_busy, (doc["doctor_id"], od), st, st + dur + 30)
                    _book(_ot_busy, (th, od), st, st + dur + 30)
                    reason = rng.choice(["Patient's blood pressure uncontrolled on the day - optimised and rebooked",
                                         "Pre-operative fitness pending (cardiology clearance)", "Patient requested a later date",
                                         "Theatre time overrun from previous case"])
                    SCHEDULE.append([_osid.next(), doc["doctor_id"], doc["doctor_name"], doc["specialization"], od.isoformat(), _hm(st), _hm(st + dur),
                                     spec["name"], th, "Rescheduled", "Elective", "Historical", s["user_id"], "", "",
                                     f"Rescheduled to {d.isoformat()} ({sched_id}): {reason}"])


def _surgeon_for(dept: str, d: date, rng, allow_leave: bool = False):
    c = [x for x in DOCTORS if x["department"] == dept and x["performs_surgery"] == "Yes" and employed(x, d) and wd(d) in x["operation_days"].split(", ")
         and (allow_leave or x["doctor_status"] != "On Leave")]
    return rng.choice(c) if c else None


def add_cancelled_and_future(patients_by_id: dict) -> None:
    rng = rng_for("ot:future")
    # Historical cancellations: patients with a surgical indication who did not have the operation
    for c in CANDIDATES:
        if rng.random() > 0.35:
            continue
        d = c["date"] + timedelta(days=rng.randint(21, 90))
        end = c["end"]
        if d >= end or d >= config.REFERENCE_DATE:
            continue
        for _ in range(7):
            doc = _surgeon_for(SURGERIES[c["key"]]["dept"], d, rng, allow_leave=True)
            if doc:
                break
            d += timedelta(days=1)
        if not doc or d >= min(end, config.REFERENCE_DATE):
            continue
        dur = rng.randint(*SURGERIES[c["key"]]["dur"])
        st, th = _place(doc, d, dur, False, _theatres_for(doc["department"], d) or ["OT-E"], rng)
        if st is None:
            continue
        _book(_doc_busy, (doc["doctor_id"], d), st, st + dur + 30)
        _book(_ot_busy, (th, d), st, st + dur + 30)
        reason = rng.choice(["Patient declined surgery after counselling", "Patient opted for conservative management",
                             "Cancelled - patient did not report on the day", "Cancelled - medically unfit (anaesthesia review)",
                             "Cancelled - insurance pre-authorisation not approved"])
        SCHEDULE.append([_osid.next(), doc["doctor_id"], doc["doctor_name"], doc["specialization"], d.isoformat(), _hm(st), _hm(st + dur),
                         SURGERIES[c["key"]]["name"], th, "Cancelled", "Elective", "Historical", c["user_id"], "", "", reason])
        c["cancelled_on"] = d
    # Future bookings (after the reference date) for living patients with a recent indication
    start = config.REFERENCE_DATE + timedelta(days=1)
    recent = [c for c in CANDIDATES if c["date"] >= date(2026, 3, 1) and patients_by_id[c["user_id"]]["death_date"] is None and "cancelled_on" not in c]
    for c in recent:
        if rng.random() > 0.7:
            continue
        d = start + timedelta(days=rng.randint(0, (config.FUTURE_SCHEDULE_END - start).days))
        doc = None
        for _ in range(7):
            doc = _surgeon_for(SURGERIES[c["key"]]["dept"], d, rng)
            if doc:
                break
            d += timedelta(days=1)
        if not doc or d > config.FUTURE_SCHEDULE_END:
            continue
        dur = rng.randint(*SURGERIES[c["key"]]["dur"])
        st, th = _place(doc, d, dur, False, _theatres_for(doc["department"], d) or ["OT-E"], rng)
        if st is None:
            continue
        _book(_doc_busy, (doc["doctor_id"], d), st, st + dur + 30)
        _book(_ot_busy, (th, d), st, st + dur + 30)
        SCHEDULE.append([_osid.next(), doc["doctor_id"], doc["doctor_name"], doc["specialization"], d.isoformat(), _hm(st), _hm(st + dur),
                         SURGERIES[c["key"]]["name"], th, "Scheduled", "Elective", "Future", c["user_id"], "", "",
                         "Pre-anaesthesia check-up and pre-operative investigations to be completed 2-7 days before surgery"])
    # Emergency on-call slots in OT-E (after elective hours) for every future day
    on_call = [x for x in DOCTORS if x["department"] in ("General Surgery", "Orthopedics") and x["performs_surgery"] == "Yes"
               and x["doctor_status"] == "Active" and x["emergency_availability"] != "No"]
    d = start
    i = 0
    while d <= config.FUTURE_SCHEDULE_END:
        doc = on_call[i % len(on_call)]
        i += 1
        s, e = 20 * 60, 23 * 60 + 59
        if _free(_doc_busy, (doc["doctor_id"], d), s, e) and _free(_ot_busy, ("OT-E", d), s, e):
            _book(_doc_busy, (doc["doctor_id"], d), s, e)
            _book(_ot_busy, ("OT-E", d), s, e)
            SCHEDULE.append([_osid.next(), doc["doctor_id"], doc["doctor_name"], doc["specialization"], d.isoformat(), "20:00", "23:59",
                             "Emergency operation slot (on-call)", "OT-E", "Emergency Slot (Reserved)", "Emergency", "Future", "", "", "",
                             f"On-call emergency surgeon for {WEEKDAYS[d.weekday()]}; OT-E is available 24x7 for emergencies"])
        d += timedelta(days=1)


def write():
    rows = []
    for s in SURG:
        rows.append([s["surgery_id"], s["user_id"], s["encounter_id"], s["admission_id"], s["surgery_date"].isoformat(), s["name"], s["category"],
                     s["reason"], s["surgeon_id"], s["anesthesiologist_id"], s["theatre"], s["start"], s["end"], f"{s['duration']} minutes",
                     s["anesthesia"], "Emergency" if s["emergency"] else "Elective", s["preop"], s["postop"], s["complications"], s["recovery"],
                     s["discharge_date"].isoformat(), s["schedule_id"]])
    write_csv(rows, SURG_COLS, "surgeries.csv")
    SCHEDULE.sort(key=lambda r: (r[4], r[5], r[8]))
    write_csv(SCHEDULE, SCHED_COLS, "operation_schedule.csv")
