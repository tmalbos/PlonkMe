"""category_images.py — Images of a drawn clue's categories (the `extra` column of its geometry file) as real files.

Each one is saved next to the clue as <geometry file name>.<category>.webp (reg_roads_00003.alberta.webp)
and the column holds that file name instead of the image itself.
"""

import base64
import glob
import io
import re
import unicodedata
from collections.abc import Callable
from pathlib import Path

import geopandas as gpd
import pyarrow.parquet as pq
from PIL import Image

from src.explore.country_clues.clues import CATEGORY_IMG_RE

DATA_RE = re.compile(r"data:image/[a-z0-9.+-]+;base64,(.+)", re.IGNORECASE | re.DOTALL)


def clean_name(name: str) -> str:
    """A category name as it appears in a file name: lower case ascii letters, digits and underscores."""
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", ascii_name.lower()).strip("_")[:56] or "area"


def image_paths(folder: Path, stem: str) -> list[Path]:
    """Every category image file of the clue whose geometry file is called <stem>.parquet."""
    return [
        p for p in folder.glob(f"{glob.escape(stem)}.*.webp") if CATEGORY_IMG_RE.fullmatch(p.name)
    ]


def image_files(path: Path) -> list[str]:
    """Names of the (existing) category image files a geometry file points at."""
    if "extra" not in pq.read_schema(path).names:
        return []
    values = pq.read_table(path, columns=["extra"]).column("extra").to_pylist()
    return sorted(
        {
            v
            for v in values
            if isinstance(v, str) and CATEGORY_IMG_RE.fullmatch(v) and (path.parent / v).is_file()
        }
    )


def clear_images(folder: Path, stem: str, keep: set[str] | frozenset[str] = frozenset()) -> None:
    for p in image_paths(folder, stem):
        if p.name not in keep:
            p.unlink(missing_ok=True)


def _webp(raw: bytes) -> bytes:
    img = Image.open(io.BytesIO(raw))
    if img.format == "WEBP":
        return raw
    out = io.BytesIO()
    img.convert("RGBA").save(out, "WEBP", quality=80)
    return out.getvalue()


def _part(owners: dict[str, str], category: str) -> str:
    """The file name part of a category. Two categories that clean to the same text get a number."""
    base = clean_name(category)
    part, n = base, 1
    while owners.get(part, category) != category:
        n += 1
        part = f"{base}_{n}"
    owners[part] = category
    return part


def rehome_images(
    path: Path,
    folder: Path,
    stem: str,
    source: Callable[[str], bytes | None] | None = None,
) -> list[str]:
    """Make every category image of the geometry file at `path` a file called <stem>.<category>.webp in `folder`
    and rewrite the file's `extra` column with those names. Returns the names of the files written.

    An image can be embedded (data URI), or a file name from another clue (it is copied under the new stem;
    `source(name)` gives its bytes, by default read from `folder`). A name that already starts with `stem`
    is left alone, unless `source` is given.
    """
    names = pq.read_schema(path).names
    if "extra" not in names or "name" not in names:
        return []
    gdf = gpd.read_parquet(path)
    read = source or (lambda n: (folder / n).read_bytes() if (folder / n).is_file() else None)
    extras = gdf["extra"].fillna("").astype(str).tolist()
    cats = gdf["name"].fillna("").astype(str).tolist()
    owners: dict[str, str] = {}
    made: list[str] = []
    changed = False
    done: dict[tuple[str, str], str] = {}
    for i, (cat, extra) in enumerate(zip(cats, extras, strict=True)):
        if (cat, extra) in done:
            extras[i] = done[cat, extra]
            continue
        data = DATA_RE.fullmatch(extra)
        raw = None
        if data:
            try:
                raw = _webp(base64.b64decode(data.group(1)))
            except Exception:  # noqa: BLE001
                raw = None
        elif CATEGORY_IMG_RE.fullmatch(extra) and (
            source is not None or not extra.startswith(f"{stem}.")
        ):
            raw = read(extra)
        else:
            continue
        changed = True
        if raw is None:
            extras[i] = done[cat, extra] = ""
            continue
        name = f"{stem}.{_part(owners, cat)}.webp"
        (folder / name).write_bytes(raw)
        extras[i] = done[cat, extra] = name
        made.append(name)
    if changed:
        gdf["extra"] = extras
        tmp = path.with_name(f"{path.name}.tmp")
        gdf.to_parquet(tmp)
        tmp.replace(path)
    return made
