"""Generate the full synthetic hospital dataset into data/knowledge/.  Usage: python scripts/generate_hospital_data.py [--patients N]"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.hospital.run_all import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
