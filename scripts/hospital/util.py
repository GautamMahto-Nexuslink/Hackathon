"""Shared helpers: seeded RNGs, date maths, ID formatting, output writers."""
from __future__ import annotations

import hashlib
import json
import random
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from . import config

WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def rng_for(name: str) -> random.Random:
    """Independent, reproducible RNG per module/purpose (stable across runs)."""
    h = int(hashlib.sha256(f"{config.SEED}:{name}".encode()).hexdigest()[:12], 16)
    return random.Random(h)


def np_rng_for(name: str) -> np.random.Generator:
    h = int(hashlib.sha256(f"{config.SEED}:np:{name}".encode()).hexdigest()[:12], 16)
    return np.random.default_rng(h)


def weighted(rng: random.Random, weights: dict):
    keys = list(weights)
    return rng.choices(keys, weights=[weights[k] for k in keys], k=1)[0]


def age_on(dob: date, on: date) -> int:
    return on.year - dob.year - ((on.month, on.day) < (dob.month, dob.day))


def age_label(dob: date, on: date) -> str:
    """Human age string; months/days for infants (what a clinician would write)."""
    days = (on - dob).days
    if days < 31:
        return f"{days} days"
    if days < 730:
        return f"{days // 30} months"
    return f"{age_on(dob, on)} years"


def add_years(d: date, years: float) -> date:
    return d + timedelta(days=int(round(years * 365.25)))


def rand_date(rng: random.Random, start: date, end: date) -> date:
    if end <= start:
        return start
    return start + timedelta(days=rng.randint(0, (end - start).days))


def clamp_date(d: date, lo: date, hi: date) -> date:
    return max(lo, min(hi, d))


def wd(d: date) -> str:
    return WEEKDAYS[d.weekday()]


def fid(prefix: str, n: int, width: int) -> str:
    return f"{prefix}{n:0{width}d}"


class Counter:
    """Monotonic ID factory, e.g. Counter('ENC', 8) -> ENC00000001."""

    def __init__(self, prefix: str, width: int):
        self.prefix, self.width, self.n = prefix, width, 0

    def next(self) -> str:
        self.n += 1
        return fid(self.prefix, self.n, self.width)


def inflation_factor(d: date) -> float:
    """Price level at date d relative to REFERENCE_DATE fee schedule."""
    years = (config.REFERENCE_DATE - d).days / 365.25
    return (1 + config.ANNUAL_PRICE_INFLATION) ** (-years)


def write_csv(rows, columns, name: str) -> Path:
    config.OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = config.OUT_DIR / name
    df = pd.DataFrame(rows, columns=columns)
    df.to_csv(path, index=False, encoding="utf-8")
    return path


def write_json(obj, name: str, out_dir: Path | None = None, indent: int | None = None) -> Path:
    out_dir = out_dir or config.OUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / name
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=indent, default=str)
    return path


def fmt_inr(x: float) -> str:
    """Indian digit grouping: 150000 -> 1,50,000."""
    x = int(round(x))
    s = str(abs(x))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts) + "," + tail
    return ("-" if x < 0 else "") + "₹" + s
