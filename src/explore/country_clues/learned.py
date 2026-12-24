"""learned.py — The clues the user marked as learned. User data: kept apart from the clue files."""

import json
import threading

from src.shared.paths import DATA_DIR

FILE_NAME = "learned_clues.json"
_LOCK = threading.Lock()


def load() -> dict[str, list[str]]:
    """Country code -> ids of its learned clues."""
    try:
        return json.loads((DATA_DIR / FILE_NAME).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def _write(data: dict[str, list[str]]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = DATA_DIR / f"{FILE_NAME}.tmp"
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(DATA_DIR / FILE_NAME)


def replace(data: dict[str, list[str]]) -> None:
    """Overwrite every mark (used when importing a backup)."""
    with _LOCK:
        _write(data)


def mark(cc: str, clue_id: str, learned: bool) -> None:
    with _LOCK:
        data = load()
        ids = set(data.get(cc, []))
        (ids.add if learned else ids.discard)(clue_id)
        data[cc] = sorted(ids)
        _write(data)
