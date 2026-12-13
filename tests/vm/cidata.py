"""Compatibility shim: the NoCloud seed builder lives in uitest.cidata."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from uitest.cidata import write_nocloud_iso  # noqa: E402,F401
