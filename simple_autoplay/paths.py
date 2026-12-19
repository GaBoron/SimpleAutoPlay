"""Local resource and output directories shared by the app and extraction tools."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
RENDERS = ROOT / "renders"
