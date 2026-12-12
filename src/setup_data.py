"""setup_data.py — Download the map data and the first clue pack.

Run by both installers. Only the clue import needs more than the standard library.

    python -m src.setup_data maps            download or update the map data in the data folder
    python -m src.setup_data clues SOURCE    download and import a clue pack (close the app first)
        SOURCE: default | none | a .cluepack file | an https:// link to a .cluepack
"""

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from src.shared.paths import DATA_DIR as DATA

MAPS_REPO = "tmalbos/PlonkMe-maps"
CLUES_REPO = "tmalbos/PlonkMe-clues"
API_BASE = "https://api.github.com"
DOWNLOAD_BASE = "https://github.com"
MAPS_ASSET = "PlonkMe-maps.zip"
DEFAULT_CLUEPACK = "official.cluepack"
MAPS_ITEMS = {"geo", "reference.db"}  # the only things a map pack may contain
MAX_CLUEPACK_MB = 1000
HEADERS = {"User-Agent": "PlonkMe-setup"}


class SetupError(Exception):
    """A problem the user can act on."""


def _open(url: str):
    return urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=60)


def _download(url: str, dest: Path, label: str, limit: int | None = None) -> None:
    try:
        with _open(url) as r, dest.open("wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            if limit is not None and total > limit:
                msg = (
                    f"{label} is too large ({total // 2**20} MB, the limit is {limit // 2**20} MB)."
                )
                raise SetupError(msg)
            done, shown = 0, -1
            while chunk := r.read(1 << 20):
                done += len(chunk)
                if limit is not None and done > limit:
                    msg = f"{label} is larger than the {limit // 2**20} MB limit."
                    raise SetupError(msg)
                f.write(chunk)
                if total and done * 10 // total != shown:
                    shown = done * 10 // total
                    print(f"{label}: {shown * 10}%", flush=True)
    except OSError as e:
        msg = f"Could not download {label} ({e})."
        raise SetupError(msg) from e


def _latest_tag(repo: str) -> str:
    try:
        with _open(f"{API_BASE}/repos/{repo}/releases/latest") as r:
            return json.load(r)["tag_name"]
    except (OSError, KeyError, ValueError) as e:
        msg = f"Could not find the latest release of {repo} ({e})."
        raise SetupError(msg) from e


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def _safe_extract(zip_path: Path, dest: Path) -> None:
    dest = dest.resolve()
    with zipfile.ZipFile(zip_path) as z:
        for name in z.namelist():
            target = (dest / name).resolve()
            if dest != target and dest not in target.parents:
                msg = f"The download contains an unsafe path ({name})."
                raise SetupError(msg)
            if name.split("/")[0] not in MAPS_ITEMS:
                msg = f"The download contains something unexpected ({name})."
                raise SetupError(msg)
        z.extractall(dest)


def _ensure_db(data: Path) -> None:
    """A new install starts from the reference database (countries, biomes, plates, road lines)."""
    db, ref = data / "geoguessr.db", data / "reference.db"
    if not db.exists() and ref.exists():
        shutil.copy2(ref, db)


def install_maps(data: Path = DATA) -> None:
    """Download the latest map pack and install it. Games, settings and clues are never touched."""
    data.mkdir(parents=True, exist_ok=True)
    tag = _latest_tag(MAPS_REPO)
    marker = data / ".maps-version"
    if (
        marker.exists()
        and marker.read_text(encoding="utf-8").strip() == tag
        and (data / "geo").is_dir()
    ):
        print(f"Map data is up to date ({tag}).")
        _ensure_db(data)
        return
    base = f"{DOWNLOAD_BASE}/{MAPS_REPO}/releases/download/{tag}"
    with tempfile.TemporaryDirectory(prefix="plonkme-") as tmp:
        tmp = Path(tmp)
        pack = tmp / MAPS_ASSET
        print(f"Downloading map data {tag}...", flush=True)
        _download(f"{base}/{MAPS_ASSET}", pack, "Map data")
        _download(f"{base}/{MAPS_ASSET}.sha256", tmp / "sum", "Checksum")
        expected = (tmp / "sum").read_text(encoding="utf-8").split()[0].lower()
        if _sha256(pack) != expected:
            msg = "The map data download is corrupt (checksum mismatch). Run the setup again."
            raise SetupError(msg)
        out = tmp / "out"
        _safe_extract(pack, out)
        for item in out.iterdir():
            target = data / item.name
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink(missing_ok=True)
            shutil.move(str(item), str(target))
    marker.write_text(tag, encoding="utf-8")
    _ensure_db(data)
    print("Map data installed.")


def _import_pack(pack: Path) -> None:
    """Import a downloaded pack. The app must not be running."""
    # The app's libraries are only needed here: the rest of this file runs on the standard library
    import logging

    from src.explore.import_clues import import_pack
    from src.geo.local_geo import DEFAULT_RESOLUTION, LocalGeo
    from src.shared import prefs

    log = DATA / "import.log"
    logging.basicConfig(filename=log, filemode="w", encoding="utf-8")
    print("Importing the clues (this takes a few minutes)...", flush=True)
    try:
        resolution = str(prefs.load().get("geo_resolution") or DEFAULT_RESOLUTION)
        local = LocalGeo(DATA / "geo", resolution)
        local.load()
        counts = import_pack(pack.read_bytes(), local)
    except Exception as e:
        msg = f"Could not import the clues: {getattr(e, 'detail', e)}"
        raise SetupError(msg) from e
    print(f"Clues added: {counts['added']}, updated: {counts['updated']}.")
    if log.stat().st_size:
        print(f"Some clues had problems, details in {log}")


def install_clues(source: str) -> None:
    """Download (or read) a clue pack and import it."""
    src = source.strip().strip('"')
    if src.lower() in {"", "none"}:
        print("No clues will be loaded.")
        return
    if src.lower().startswith("http://"):
        msg = "Only https:// links are accepted."
        raise SetupError(msg)
    with tempfile.TemporaryDirectory(prefix="plonkme-") as tmp:
        _import_pack(fetch_cluepack(src, Path(tmp)))


def fetch_cluepack(source: str, folder: Path) -> Path:
    """The clue pack as a local file: copied from the link, or the file itself."""
    limit = MAX_CLUEPACK_MB * 2**20
    if source == "default":
        url = f"{DOWNLOAD_BASE}/{CLUES_REPO}/releases/latest/download/{DEFAULT_CLUEPACK}"
    elif source.lower().startswith("https://"):
        url = source
    else:
        path = Path(source)
        if not path.is_file() or path.suffix.lower() != ".cluepack" or path.stat().st_size > limit:
            msg = f"{source} is not a .cluepack file of up to {MAX_CLUEPACK_MB} MB."
            raise SetupError(msg)
        return path
    out = folder / "download.cluepack"
    _download(url, out, "Clue pack", limit)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("maps")
    sub.add_parser("clues").add_argument("source")
    args = ap.parse_args()
    try:
        install_maps() if args.cmd == "maps" else install_clues(args.source)
    except SetupError as e:
        sys.exit(f"Error: {e}")


if __name__ == "__main__":
    main()
