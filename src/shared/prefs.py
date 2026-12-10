"""prefs.py — Small local preferences file (map source, Google API key).

Lives in local_settings.json in the data folder. It holds a secret (the API key): keep it private.
"""

import json
import threading

from src.shared.paths import DATA_DIR

PREFS_FILE = DATA_DIR / "local_settings.json"
_LOCK = threading.Lock()


def load() -> dict:
    try:
        data = json.loads(PREFS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def update(**values) -> dict:
    """Set the given values. A value of None removes that entry."""
    with _LOCK:
        data = load()
        for k, v in values.items():
            if v is None:
                data.pop(k, None)
            else:
                data[k] = v
        PREFS_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = PREFS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(PREFS_FILE)
        return data
