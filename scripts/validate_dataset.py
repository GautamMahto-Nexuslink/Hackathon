"""Validate the synthetic hospital dataset.  Usage: python scripts/validate_dataset.py [--dir data/knowledge]"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.hospital.validate_dataset import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
