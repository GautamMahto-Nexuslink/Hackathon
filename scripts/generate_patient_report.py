"""Patient-specific medical report from the generated synthetic dataset.

Usage:
    python scripts/generate_patient_report.py PAT000001
    python scripts/generate_patient_report.py PAT000001 --format json
    python scripts/generate_patient_report.py PAT000001 --out report.md

The report only retrieves data from data/knowledge/ - it never invents patient information.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.hospital.patient_records import Store, to_text  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Generate a chronological medical report for one synthetic patient.")
    ap.add_argument("patient_id", help="e.g. PAT000001")
    ap.add_argument("--format", choices=["text", "json"], default="text")
    ap.add_argument("--dir", default=str(ROOT / "data" / "knowledge"), help="dataset directory")
    ap.add_argument("--out", help="write to this file instead of stdout")
    a = ap.parse_args(argv)
    try:
        rep = Store(a.dir).report(a.patient_id.strip().upper())
    except KeyError as e:
        print(str(e), file=sys.stderr)
        return 2
    out = json.dumps(rep, indent=2, ensure_ascii=False, default=str) if a.format == "json" else to_text(rep)
    if a.out:
        Path(a.out).write_text(out, encoding="utf-8")
    else:
        print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
