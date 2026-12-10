"""paths.py — The one place that decides where the user's data lives. Standard library only.

The installers write the data folder they set up to data_dir.txt, next to src/. The PLONKME_DATA
environment variable wins over it. With neither (a source checkout) it is <project>/data.
"""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
POINTER_FILE = ROOT / "data_dir.txt"


def _data_dir() -> Path:
    chosen = os.environ.get("PLONKME_DATA", "").strip()
    if not chosen and POINTER_FILE.is_file():
        chosen = POINTER_FILE.read_text(encoding="utf-8-sig").strip()  # Windows adds a BOM
    return Path(chosen).expanduser().resolve() if chosen else ROOT / "data"


DATA_DIR = _data_dir()
