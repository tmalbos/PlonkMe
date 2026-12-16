"""import_clues.py — import a `.cluepack` file, replacing clues of the same country + id or adding them."""

import hashlib
import io
import json
import logging
import re
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pyarrow.parquet as pq
import yaml
from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from src.api.deps import get_ctx
from src.explore.country_clues import decks as deck_store
from src.explore.country_clues.category_images import image_files, image_paths, rehome_images
from src.explore.country_clues.clue_relations import _set_rels, _sync_relations
from src.explore.country_clues.clues import (
    _LOCK,
    ASSET_RE,
    CATEGORY_IMG_RE,
    CLUES_DIR,
    GEOM_KINDS,
    KINDS,
    _apply_medal,
    _cc,
    _load,
    _make_levels,
    _next_name,
    _next_num,
    _overlay_name,
    _save,
    _set_has,
    _valid,
    _write_overlay,
)
from src.explore.country_clues.edit_mode.auto_fillers.tags import GENERAL_TAGS, LOCATION_TAGS
from src.explore.country_clues.projection_rules import projection_for
from src.explore.country_clues.regional_map_overlay import _render_overlay
from src.explore.export_clues import FORMAT, KEEP
from src.shared.paths import DATA_DIR

logger = logging.getLogger("uvicorn.error")
router = APIRouter()

ID_RE = re.compile(r"[\w-]{1,100}")
REL_TYPES = {"same_as", "similar_to", "group"}
LEGACY_TAGS = {"Topography": "Landscape"}  # tags of packs made before the rename

# What the pack last gave each clue, so a later import can merge field by field instead of overwriting.
# Per clue ("CC/id"): {"pack": hash of each field as the pack had it, "disk": hash of each field as installed}.
STATE_FILE = DATA_DIR / "clue_pack_state.json"
FIELDS = [k for k in KEEP if k != "id"] + list(KINDS)
UNKNOWN = "?"  # baseline of something we can't vouch for: it always counts as edited by the user


def _h(value) -> str | None:
    if value is None:
        return None
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def _file_h(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _combine(main: bytes, images: list[bytes | None]) -> str:
    """Hash of a geometry file together with the category images it points at (none = same as the file alone)."""
    h = hashlib.sha256(main)
    for img in images:
        h.update(b"|" + (hashlib.sha256(img).digest() if img is not None else b"-"))
    return h.hexdigest()


def _pack_images(z: zipfile.ZipFile, cc: str, data: bytes) -> list[bytes | None]:
    """The bytes of the category images a polygons file of the pack points at (by name order)."""
    try:
        extras = pq.read_table(io.BytesIO(data), columns=["extra"]).column("extra").to_pylist()
    except Exception:  # noqa: BLE001
        return []
    names = sorted({v for v in extras if isinstance(v, str) and CATEGORY_IMG_RE.fullmatch(v)})
    return [_pack_file(z, cc, n) for n in names]


def _geo_h(path: Path) -> str | None:
    """Same hash for a polygons file on this computer: the file plus its category image files."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    try:
        names = image_files(path)
    except Exception:  # noqa: BLE001
        names = []
    images = []
    for n in names:
        try:
            images.append((path.parent / n).read_bytes())
        except OSError:
            images.append(None)
    return _combine(data, images)


def _load_state() -> dict:
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    clues = data.get("clues") if isinstance(data, dict) else None
    return clues if isinstance(clues, dict) else {}


def _save_state(clues: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"clues": clues}), encoding="utf-8")
    tmp.replace(STATE_FILE)


def _pack_fp(c: dict, cc: str, z: zipfile.ZipFile) -> dict:
    """What the pack says about a clue, per field: a hash of each value and of each file's bytes."""
    fp = {f: _h(c.get(f)) for f in FIELDS if f not in KINDS}
    for kind in KINDS:
        name = c.get(kind)
        ok = isinstance(name, str) and ASSET_RE.fullmatch(name) and ".overlay." not in name
        data = _pack_file(z, cc, name) if ok else None
        if data is None:
            fp[kind] = None
        else:
            fp[kind] = _combine(data, _pack_images(z, cc, data) if kind == "polygons" else [])
    return fp


def _current(old: dict, folder: Path) -> dict:
    """The same hashes for a clue as it is on this computer now."""
    cur = {f: _h(old.get(f)) for f in FIELDS if f not in KINDS}
    for kind in KINDS:
        name = old.get(kind)
        ok = isinstance(name, str) and ASSET_RE.fullmatch(name)
        if not ok:
            cur[kind] = None
        else:
            cur[kind] = (_geo_h if kind == "polygons" else _file_h)(folder / name)
    return cur


def _assumed_disk(entry: dict) -> dict:
    """A clue that exists but was never tracked: its plain fields count as edited when they differ from
    the pack's, and its files are always protected (their installed bytes are unknown).
    """
    out = {f: _h(entry.get(f)) for f in FIELDS if f not in KINDS}
    out.update(dict.fromkeys(KINDS, UNKNOWN))
    return out


def _merge(old, entry, groups, fp, pack_base, disk_base, folder):
    """Field by field: the pack's value is taken only where the pack changed it AND the user did not.
    Returns (merged clue, fields taken from the pack, old files the merge replaces).
    """
    cur = _current(old, folder)
    final = dict(old)
    taken: set[str] = set()
    gone: list[Path] = []
    for f in FIELDS:
        if fp[f] == pack_base.get(f, UNKNOWN) or cur[f] != disk_base.get(f, UNKNOWN):
            continue  # the pack didn't change it, or the user did: the user's version stays
        taken.add(f)
        if f in KINDS:
            name = old.get(f)
            if isinstance(name, str) and ASSET_RE.fullmatch(name):
                gone.append(folder / name)
            if f in GEOM_KINDS:  # the overlay is drawn from the geometry: it gets rebuilt
                over = old.get("overlay")
                if isinstance(over, str) and ASSET_RE.fullmatch(over):
                    gone.append(folder / over)
                final.pop("overlay", None)
            if f == "polygons":
                gone += [folder / n for n in (old.get("levels") or {}).values()]
                final.pop("levels", None)
                if name:
                    gone += image_paths(folder, Path(name).stem)
        if entry.get(f) is None:
            final.pop(f, None)
        else:
            final[f] = entry[f]
    return final, taken, gone


def _rels(raw) -> list[dict]:
    out = []
    for r in raw if isinstance(raw, list) else []:
        if not isinstance(r, dict):
            continue
        cc, cid = str(r.get("cc") or "").upper(), r.get("id")
        if (
            r.get("type") in REL_TYPES
            and re.fullmatch(r"[A-Z]{2}", cc)
            and isinstance(cid, str)
            and ID_RE.fullmatch(cid)
        ):
            out.append({"type": r["type"], "cc": cc, "id": cid})
    return out


def _pack_file(z: zipfile.ZipFile, cc: str, name: str) -> bytes | None:
    try:
        return z.read(f"{cc}/files/{name}")
    except KeyError:
        return None


def _build(
    c: dict, cc: str, z: zipfile.ZipFile, folder: Path
) -> tuple[dict, list[Path], dict[str, list[Path]]] | None:
    """A clue of the pack as a local entry, its files copied into `folder` under new names.
    Also returns the files of each kind (the polygons' own images travel with the polygons).
    """
    cid, scope = c.get("id"), c.get("scope")
    tags = c.get("tags") if isinstance(c.get("tags"), list) else []
    tags = [LEGACY_TAGS.get(t, t) if isinstance(t, str) else t for t in tags]
    loc = [t for t in tags if t in LOCATION_TAGS]
    gen = [t for t in tags if t in GENERAL_TAGS]
    info = str(c.get("info") or "").strip()
    if not (
        isinstance(cid, str)
        and ID_RE.fullmatch(cid)
        and scope in {"nat", "reg"}
        and len(loc) == 1
        and len(gen) == 1
        and info
    ):
        return None
    entry = {k: c[k] for k in KEEP if c.get(k) is not None}
    entry.update(tags=[loc[0], gen[0]], info=info)
    deck = deck_store.clean(c.get("deck"))
    if deck:
        entry["deck"] = deck
    else:
        entry.pop("deck", None)
    if not isinstance(entry.get("relation_notes"), dict):
        entry.pop("relation_notes", None)
    rels = _rels(c.get("relations"))
    if rels:
        entry["relations"] = rels
    else:
        entry.pop("relations", None)

    folder.mkdir(parents=True, exist_ok=True)
    num = _next_num(folder, scope, gen[0])  # one number for every file of this clue
    mine: list[Path] = []
    groups: dict[str, list[Path]] = {}
    for kind in KINDS:
        name = c.get(kind)
        if not isinstance(name, str) or not ASSET_RE.fullmatch(name) or ".overlay." in name:
            continue
        if scope == "nat" and kind != "image":
            continue
        try:
            data = z.read(f"{cc}/files/{name}")
        except KeyError:
            continue
        out = folder / _next_name(folder, scope, gen[0], Path(name).suffix, num)
        out.write_bytes(data)
        mine.append(out)
        entry[kind] = out.name
        groups[kind] = [out]
        if kind == "polygons":
            images = rehome_images(out, folder, out.stem, lambda n: _pack_file(z, cc, n))
            mine += [folder / n for n in images]
            groups[kind] += [folder / n for n in images]
    if not _valid(entry):
        for p in mine:
            p.unlink(missing_ok=True)
        return None
    if "image" not in entry:
        entry.pop("blur", None)
    return entry, mine, groups


def _import(raw: bytes, request: Request) -> dict:
    if not raw:
        raise HTTPException(422, "Empty file")
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as e:
        raise HTTPException(422, "That is not a clue pack.") from e
    local = get_ctx(request).local_geo
    bad = "That clue pack is damaged or not supported."
    with z:
        try:
            manifest = json.loads(z.read("manifest.json"))
            if manifest.get("format") != FORMAT:
                raise HTTPException(422, "That clue pack was made by a different version.")
            packs: dict[str, list[dict]] = {}
            for name in manifest["countries"]:
                code = _cc(name)
                data = yaml.safe_load(z.read(f"{code}/clues.yaml")) or []
                if not isinstance(data, list):
                    raise ValueError  # noqa: TRY301
                packs[code] = [c for c in data if isinstance(c, dict)]
        except (KeyError, ValueError, TypeError, AttributeError, yaml.YAMLError) as e:
            raise HTTPException(422, bad) from e

        counts = {"added": 0, "updated": 0, "skipped": 0}
        written: list[Path] = []
        stale: list[Path] = []
        touched: list[
            tuple[str, dict, list[dict]]
        ] = []  # (country, new entry, relations it had before)
        books: dict[str, list[dict]] = {}
        seen: set[tuple] = set()
        plan: dict[
            tuple, tuple[dict, set, dict]
        ] = {}  # (cc, id) -> (pack hashes, fields taken, old baseline)
        redo: set[tuple] = set()  # clues whose overlay / levels must be drawn again

        def items_of(code: str) -> list[dict]:
            if code not in books:
                books[code] = _load(code)
            return books[code]

        with _LOCK:
            state = _load_state()
            new_state = dict(state)
            try:
                for cc, clues in packs.items():
                    folder = CLUES_DIR / cc
                    items = items_of(cc)
                    for c in clues:
                        key = (cc, c.get("id"))
                        if key in seen:
                            counts["skipped"] += 1
                            continue
                        seen.add(key)
                        at = next((i for i, o in enumerate(items) if o.get("id") == key[1]), None)
                        fp = _pack_fp(c, cc, z)
                        base = state.get(f"{cc}/{key[1]}")
                        if base is not None and (at is None or base.get("pack") == fp):
                            continue  # deleted by the user, or untouched by the pack: leave it alone
                        built = _build(c, cc, z, folder)
                        if built is None:
                            counts["skipped"] += 1
                            continue
                        entry, files, groups = built
                        if at is None:
                            written += files
                            items.append(entry)
                            counts["added"] += 1
                            before: list[dict] = []
                            redo.add(key)
                            plan[key] = (fp, set(FIELDS), {})
                        else:
                            old = items[at]
                            prev = (base or {}).get("disk") or _assumed_disk(entry)
                            final, taken, gone = _merge(
                                old, entry, groups, fp, (base or {}).get("pack") or {}, prev, folder
                            )
                            used = [p for f in taken if f in KINDS for p in groups.get(f, [])]
                            if taken and not _valid(final):
                                counts["skipped"] += 1
                                for p in files:
                                    p.unlink(missing_ok=True)
                                continue
                            for p in files:
                                if p not in used:
                                    p.unlink(missing_ok=True)
                            plan[key] = (fp, taken, prev)
                            if not taken:
                                continue  # the pack changed things, but only ones the user also changed
                            written += used
                            stale += gone
                            items[at] = final
                            counts["updated"] += 1
                            before = list(old.get("relations") or [])
                            entry = final
                            if taken & {*GEOM_KINDS, "geo_size"}:
                                redo.add(key)
                        touched.append((cc, entry, before))

                # Relations may only point at clues that exist now, then the other ends are brought in line.
                for cc, entry, _ in touched:
                    rels = [
                        r
                        for r in entry.get("relations") or []
                        if (r["type"] != "group" or r["cc"] == cc)
                        and (r["cc"], r["id"]) != (cc, entry["id"])
                        and any(o.get("id") == r["id"] for o in items_of(r["cc"]))
                    ]
                    _set_rels(entry, rels)
                for cc, entry, before in touched:
                    _sync_relations(books, cc, entry, before, entry.get("relations") or [])

                # Overlay pictures and medals are rebuilt, never imported.
                for cc, entry, _ in touched:
                    folder = CLUES_DIR / cc
                    if (cc, entry["id"]) not in redo:
                        _apply_medal(cc, entry, request, folder)
                        continue
                    geo = next((k for k in GEOM_KINDS if entry.get(k)), None)
                    if entry["scope"] == "reg" and geo:
                        svg = _render_overlay(
                            cc,
                            folder / entry[geo],
                            local,
                            projection_for(cc),
                            entry.get("geo_size"),
                        )
                        if svg:
                            entry["overlay"] = _overlay_name(entry[geo])
                            _write_overlay(folder, entry["overlay"], svg)
                            written.append(folder / entry["overlay"])
                    levels = _make_levels(folder, entry)
                    if levels:
                        entry["levels"] = levels
                        written += [folder / n for n in levels.values()]
                    _apply_medal(cc, entry, request, folder)

                # What the pack gave each clue is remembered, so the next import can tell edits from untouched fields.
                for (cc, cid), (fp, taken, prev) in plan.items():
                    mine = next((o for o in items_of(cc) if o.get("id") == cid), None)
                    if mine is None:
                        continue
                    now = _current(mine, CLUES_DIR / cc)
                    new_state[f"{cc}/{cid}"] = {
                        "pack": fp,
                        "disk": {f: now[f] if f in taken else prev.get(f, UNKNOWN) for f in FIELDS},
                    }

                for code, its in books.items():
                    _save(code, its)
                    _set_has(code, its)
            except Exception:
                for p in written:
                    p.unlink(missing_ok=True)
                raise
            for p in stale:
                p.unlink(missing_ok=True)
            try:
                _save_state(new_state)
            except OSError:
                logger.warning("Could not save the clue pack state", exc_info=True)

        listed = manifest.get("decks") if isinstance(manifest.get("decks"), list) else []
        deck_store.add([*listed, *(e.get("deck") for _, e, _ in touched)])
    return counts


def import_pack(raw: bytes, local_geo) -> dict:
    """Import a pack with no server running (the installers use this)."""
    state = SimpleNamespace(ctx=SimpleNamespace(local_geo=local_geo))
    return _import(raw, SimpleNamespace(app=SimpleNamespace(state=state)))


@router.post("/clue-pack/import")
async def pack_import(request: Request):
    return await run_in_threadpool(_import, await request.body(), request)
