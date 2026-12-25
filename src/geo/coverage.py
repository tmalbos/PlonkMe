"""coverage.py — The Street View coverage snapshot: where it is kept and where it is downloaded from (sv-map)."""

import json
import urllib.request

from src.shared.paths import DATA_DIR

SNAPSHOT_FILE = DATA_DIR / "coverage.pmtiles"
_META_FILE = DATA_DIR / "coverage.json"
INDEX_URL = "https://d3q761cy2sygif.cloudfront.net/index.json"


def is_snapshot(path) -> bool:
    """A version 3 PMTiles archive of PNG tiles."""
    with path.open("rb") as file:
        header = file.read(127)
    return len(header) == 127 and header[:8] == b"PMTiles\x03" and header[99] == 2


def current() -> str | None:
    """Name of the stored snapshot, or None when there is none."""
    if not SNAPSHOT_FILE.is_file():
        return None
    try:
        return json.loads(_META_FILE.read_text(encoding="utf-8"))["snapshot"]
    except (OSError, ValueError, KeyError):
        return ""


def store(path, snapshot: str) -> None:
    """Make `path` (in the data folder) the stored snapshot."""
    path.replace(SNAPSHOT_FILE)
    _META_FILE.write_text(json.dumps({"snapshot": snapshot}), encoding="utf-8")


def open_url(url: str):
    if not url.startswith("https://"):
        msg = f"Not an https link: {url}"
        raise ValueError(msg)
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "PlonkMe"}), timeout=60)


def latest() -> tuple[str, str]:
    """(name, link) of the newest snapshot."""
    with open_url(INDEX_URL) as response:
        entries = json.load(response)
    newest = max((e for e in entries if e.get("tile_type") == "svmap"), key=lambda e: e["id"])
    return newest["id"], newest["pmtiles"]
