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


def mark(cc: str, clue_id: str, learned: bool, parts: list[str] | None = None, replace: bool = False) -> None:
    """Mark a whole clue, or only some areas of a map-only one (kept as "id#area")."""
    with _LOCK:
        data = load()
        ids = set(data.get(cc, []))
        keys = [f"{clue_id}#{part}" for part in parts] if parts else [clue_id]
        if replace:  # these areas are now the only ones known
            ids -= {i for i in ids if i == clue_id or i.startswith(f"{clue_id}#")}
            keys = [f"{clue_id}#{part}" for part in parts or []]
        if learned:
            ids.update(keys)
        else:  # unmarking the whole clue forgets its areas too
            ids -= set(keys) if parts else {i for i in ids if i == clue_id or i.startswith(f"{clue_id}#")}
        data[cc] = sorted(ids)
        _write(data)
