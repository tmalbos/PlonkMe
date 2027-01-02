"""coast_tagger.py — Technical tool: tag by hand which parts of a country's full-resolution outline are coast.

The outline is the dissolve of the country's full admin polygons (data/geo/full/admin/{CC}.parquet), the same one
scripts/convert_geo.py builds. The coast is stored as a flag per outline edge, so it is always made of the country's own
vertices, whatever the source of the coastline file was.

    GET  /technical/coast/countries           -> countries that have a full admin file
    POST /technical/coast/open   {code}       -> builds the outline; pre-tags the stored full coast when there is one
    GET  /technical/coast/rings               -> int32 first vertex of every ring + the end (binary)
    GET  /technical/coast/view?w&s&e&n&z      -> vertices in view (degrees box), thinned to ~1 per screen pixel (binary)
    POST /technical/coast/edit   {code, op}   -> tag / untag: "range" between two nodes, "box" of nodes, a whole "ring"
    POST /technical/coast/undo | /redo   {code}
    POST /technical/coast/save   {code}       -> writes data/geo/{res}/coast/{CC}.parquet at every resolution

Big countries: the outline lives in flat numpy arrays and is cut in chunks of CHUNK vertices with their own bounding
box. A view only touches the chunks inside the box, and each one is thinned by a fixed stride (about one vertex per
screen pixel), so the cost follows what is on screen, not the size of the country.
"""

from __future__ import annotations

import logging
import re
import threading
from typing import Annotated, Literal

import geopandas as gpd
import numpy as np
import shapely
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from starlette.responses import Response

from src.i18n.errors import LocalizedHTTPException
from src.shared.paths import DATA_DIR

router = APIRouter(prefix="/technical/coast")
log = logging.getLogger(__name__)

GEO = DATA_DIR / "geo"
CHUNK = 512  # vertices per chunk
BUDGET = 120_000  # most vertices sent for one view
UNDO_MAX = 200
_lock = threading.RLock()
_cur: Outline | None = None  # one country at a time (they are big)


def _merc_y(lat):
    s = np.sin(np.radians(np.clip(lat, -85.0511, 85.0511)))
    return 0.5 - np.log((1 + s) / (1 - s)) / (4 * np.pi)


def _gather(starts: np.ndarray, lens: np.ndarray) -> np.ndarray:
    """Concatenated ranges [start, start + len) as one index array."""
    offs = np.cumsum(lens) - lens
    return np.arange(int(lens.sum())) + np.repeat(starts - offs, lens)


class Outline:
    def __init__(self, code: str) -> None:
        self.code = code
        path = GEO / "full" / "admin" / f"{code}.parquet"
        if not path.is_file():
            raise LocalizedHTTPException(404, "no_full_admin_file", code=code)
        geoms = np.asarray(
            gpd.read_parquet(path, columns=["geometry"]).geometry.values, dtype=object
        )
        try:
            outline = shapely.coverage_union_all(geoms)
        except Exception:  # noqa: BLE001
            outline = shapely.union_all(shapely.make_valid(geoms))
        del geoms
        rings = shapely.get_parts(shapely.boundary(outline))
        rings = rings[~shapely.is_empty(rings)]
        xy, ring = shapely.get_coordinates(rings, return_index=True)
        del rings, outline
        self.x = np.ascontiguousarray(xy[:, 0])
        self.y = np.ascontiguousarray(xy[:, 1])
        del xy
        n = len(self.x)
        self.rs = np.r_[
            np.flatnonzero(np.r_[True, ring[1:] != ring[:-1]]), n
        ]  # first vertex of every ring, then n
        self.edge_ok = np.r_[
            ring[:-1] == ring[1:], False
        ]  # edge k joins vertex k and k+1 inside one ring
        del ring
        self.tag = np.zeros(n, dtype=np.uint8)  # per edge: 1 = coast
        self.n_tagged = 0
        self.undo: list = []
        self.redo: list = []
        self._chunks()

    # ── chunks ──────────────────────────────────────────────────────────────

    def _chunks(self) -> None:
        sizes = np.diff(self.rs)
        cnt = (sizes + CHUNK - 1) // CHUNK
        self.cring = np.repeat(np.arange(len(sizes)), cnt)
        within = np.arange(int(cnt.sum())) - np.repeat(np.cumsum(cnt) - cnt, cnt)
        self.cs = self.rs[self.cring] + within * CHUNK  # first vertex of each chunk
        self.ce = np.minimum(self.cs + CHUNK, self.rs[self.cring + 1])  # one past its last vertex
        self.minx = np.minimum.reduceat(
            self.x, self.cs
        )  # chunks tile the vertex array, so reduceat is exact
        self.maxx = np.maximum.reduceat(self.x, self.cs)
        self.miny = np.minimum.reduceat(self.y, self.cs)
        self.maxy = np.maximum.reduceat(self.y, self.cs)
        my = _merc_y(self.y)
        seg = np.hypot(np.diff(self.x) / 360, np.diff(my))
        seg = np.r_[np.where(self.edge_ok[:-1], seg, 0), 0.0]
        del my
        self.cspace = np.add.reduceat(seg, self.cs) / np.maximum(
            self.ce - self.cs - 1, 1
        )  # mean edge length (mercator 0..1)
        del seg
        first = np.r_[0, np.flatnonzero(np.diff(self.cring)) + 1]  # first chunk of each ring
        rx0, rx1 = np.minimum.reduceat(self.minx, first), np.maximum.reduceat(self.maxx, first)
        ry0, ry1 = np.minimum.reduceat(self.miny, first), np.maximum.reduceat(self.maxy, first)
        self.ring_size = np.maximum(
            (rx1 - rx0) / 360, _merc_y(ry0) - _merc_y(ry1)
        )  # biggest side of each ring, mercator 0..1

    # ── seeding from the stored coast ───────────────────────────────────────

    def seed(self, coast) -> int:
        """Tag the edges of the stored coast lines (made of this outline's own vertices). Returns unmatched points."""
        c, line = shapely.get_coordinates(shapely.get_parts(coast), return_index=True)
        if not len(c):
            return 0
        uniq, inv = np.unique(self.x + 1j * self.y, return_inverse=True)
        inv = inv.ravel()
        pos = np.minimum(np.searchsorted(uniq, c[:, 0] + 1j * c[:, 1]), len(uniq) - 1)
        ok = uniq[pos] == c[:, 0] + 1j * c[:, 1]
        pair = (line[:-1] == line[1:]) & ok[:-1] & ok[1:]
        a, b = pos[:-1][pair], pos[1:][pair]
        coast_keys = np.minimum(a, b).astype(np.int64) * len(uniq) + np.maximum(a, b)
        v0, v1 = inv[:-1], inv[1:]
        keys = np.minimum(v0, v1).astype(np.int64) * len(uniq) + np.maximum(v0, v1)
        hit = np.r_[np.isin(keys, coast_keys), False] & self.edge_ok
        self.tag[hit] = 1
        self.n_tagged = int(hit.sum())
        return int((~ok).sum())

    # ── what is in view ─────────────────────────────────────────────────────

    def view(self, w: float, s: float, e: float, n: float, z: float) -> bytes:
        px = 1 / (256 * 2**z)  # one screen pixel, in mercator 0..1
        vis = (self.maxx >= w) & (self.minx <= e) & (self.maxy >= s) & (self.miny <= n)
        vis &= self.ring_size[self.cring] >= 0.7 * px  # a ring under a pixel is not worth drawing
        cs = np.flatnonzero(vis)
        a = self.cs[cs]
        end = np.minimum(
            self.ce[cs], self.rs[self.cring[cs] + 1] - 1
        )  # last vertex of the run, inclusive
        keep = end > a
        cs, a, end = cs[keep], a[keep], end[keep]
        span = end - a
        space = np.maximum(self.cspace[cs], 1e-18)
        target = px
        for _ in range(16):  # coarser until it fits the budget
            stride = np.minimum(
                np.maximum(np.floor(target / space), 1), np.maximum(span, 1)
            ).astype(np.int64)
            m = span // stride + 1 + (span % stride != 0)
            if m.sum() <= BUDGET:
                break
            target *= 1.5
        total = int(m.sum())
        offs = np.cumsum(m) - m
        idx = np.repeat(a, m) + (np.arange(total) - np.repeat(offs, m)) * np.repeat(stride, m)
        idx[offs + m - 1] = end  # a run always ends on its true last vertex
        first = np.zeros(total, dtype=np.uint8)
        first[offs] = 1
        # A shown segment stands for all the edges between two shown vertices. It is coast only if every one of them
        # is, so a small gap is never thinned away when zoomed out.
        seg = np.flatnonzero(first[1:] == 0)
        bounds = np.empty(2 * len(seg), dtype=np.int64)
        bounds[0::2], bounds[1::2] = idx[seg], idx[seg + 1]
        tag = np.zeros(total, dtype=np.uint8)
        if len(seg):
            tag[seg] = np.minimum.reduceat(self.tag, bounds)[0::2]
        x = (self.x[idx] + 180) / 360
        y = _merc_y(self.y[idx])
        return b"".join(
            (
                np.array([total, len(a)], dtype="<i4").tobytes(),
                x.astype("<f8").tobytes(),
                y.astype("<f8").tobytes(),
                idx.astype("<i4").tobytes(),
                tag.tobytes(),
                first.tobytes(),
            )
        )

    # ── edits ───────────────────────────────────────────────────────────────

    def ring_of(self, vertex: int) -> int:
        return int(np.searchsorted(self.rs, vertex, side="right")) - 1

    def arc(self, a: int, b: int, other: bool) -> list[tuple[int, int]]:
        """Edge ranges between nodes a and b of one ring: the shorter way round, or the other one."""
        r = self.ring_of(a)
        if not self.rs[r] <= b < self.rs[r + 1]:
            raise LocalizedHTTPException(400, "different_rings")
        gs, edges = int(self.rs[r]), int(self.rs[r + 1]) - int(self.rs[r]) - 1
        la, lb = (a - gs) % edges, (b - gs) % edges
        f = (lb - la) % edges
        if f == 0:
            return []
        start, length = (la, f) if (f <= edges - f) != other else (lb, edges - f)
        if start + length <= edges:
            return [(gs + start, gs + start + length)]
        return [(gs + start, gs + edges), (gs, gs + start + length - edges)]

    def ring_edges(self, vertex: int) -> list[tuple[int, int]]:
        r = self.ring_of(vertex)
        return [(int(self.rs[r]), int(self.rs[r + 1]) - 1)]

    def box_edges(self, w: float, s: float, e: float, n: float) -> np.ndarray:
        vis = (self.maxx >= w) & (self.minx <= e) & (self.maxy >= s) & (self.miny <= n)
        cs = np.flatnonzero(vis)
        if not len(cs):
            return np.empty(0, dtype=np.int64)
        idx = _gather(self.cs[cs], self.ce[cs] - self.cs[cs])
        x, y = self.x[idx], self.y[idx]
        inside = (x >= w) & (x <= e) & (y >= s) & (y <= n)
        j = np.flatnonzero(inside[:-1] & inside[1:] & (idx[1:] == idx[:-1] + 1))
        k = idx[j]
        return k[self.edge_ok[k]]

    def _set(self, changed: np.ndarray, value: int, record: bool = True) -> int:
        if not len(changed):
            return 0
        self.tag[changed] = value
        self.n_tagged += len(changed) if value else -len(changed)
        if record:
            cut = (
                np.flatnonzero(np.diff(changed) != 1) + 1
            )  # contiguous runs, so a big range stays tiny
            starts, ends = np.r_[0, cut], np.r_[cut, len(changed)]
            self.undo.append((changed[starts], changed[ends - 1] + 1, value))
            del self.undo[:-UNDO_MAX]
            self.redo.clear()
        return len(changed)

    def apply(self, ranges: list[tuple[int, int]], edges: list[np.ndarray], value: int) -> int:
        """Set the edges of a whole selection at once (one undo step). Edges that already have the value are left alone."""
        parts = [np.flatnonzero(self.tag[a:b] != value) + a for a, b in ranges]
        parts += [e[self.tag[e] != value] for e in edges]
        return self._set(
            np.unique(np.concatenate(parts)) if parts else np.empty(0, dtype=np.int64), value
        )

    def _replay(self, entry, value: int) -> None:
        starts, ends, _ = entry
        for a, b in zip(starts, ends, strict=True):
            self.tag[a:b] = value
            self.n_tagged += int(b - a) if value else -int(b - a)

    def undo_one(self) -> bool:
        if not self.undo:
            return False
        entry = self.undo.pop()
        self._replay(entry, 1 - entry[2])
        self.redo.append(entry)
        return True

    def redo_one(self) -> bool:
        if not self.redo:
            return False
        entry = self.redo.pop()
        self._replay(entry, entry[2])
        self.undo.append(entry)
        return True

    # ── the result ──────────────────────────────────────────────────────────

    def lines(self):
        """The tagged edges as lines of this outline's own vertices (a run that wraps the ring start is joined)."""
        t = self.tag.astype(np.int8)
        d = np.diff(np.r_[0, t, 0])
        starts, ends = (
            np.flatnonzero(d == 1),
            np.flatnonzero(d == -1) - 1,
        )  # runs of tagged edges, inclusive
        if not len(starts):
            return shapely.MultiLineString()
        r = np.searchsorted(self.rs, starts, side="right") - 1
        head = starts == self.rs[r]
        tail = ends == self.rs[r + 1] - 2
        whole = head & tail
        head_of = {int(q): i for i, q in enumerate(r) if head[i] and not whole[i]}
        tail_of = {int(q): i for i, q in enumerate(r) if tail[i] and not whole[i]}

        def pts(i):
            return np.column_stack(
                (self.x[starts[i] : ends[i] + 2], self.y[starts[i] : ends[i] + 2])
            )

        out = []
        for i in range(len(starts)):
            q = int(r[i])
            if head[i] and not whole[i] and q in tail_of:
                continue  # joined when its tail run comes up
            if tail[i] and not whole[i] and q in head_of:
                out.append(np.vstack([pts(i), pts(head_of[q])[1:]]))
            else:
                out.append(pts(i))
        return shapely.MultiLineString(out)

    def save(self) -> int:
        """Write the coast at every resolution, simplified in the same mapshaper run as the stored full admin.

        When the user removed the whole coast, the country's coast files are deleted instead."""
        from scripts import (
            convert_geo as cg,
        )

        raw = self.lines()
        if raw.is_empty:
            # Without an edit, nothing tagged can just mean the stored coast didn't match the outline.
            if not (self.undo and _stored(self.code)):
                raise LocalizedHTTPException(400, "nothing_tagged")
            for res in cg.RESOLUTIONS:
                (GEO / res / "coast" / f"{self.code}.parquet").unlink(missing_ok=True)
            return 0
        full = gpd.read_parquet(GEO / "full" / "admin" / f"{self.code}.parquet")
        bounds = cg._mainland_bounds(full.geometry.values)  # noqa: SLF001
        for res, side in cg.RESOLUTIONS.items():
            coast = raw
            if side:
                simplify = [
                    "-simplify",
                    f"interval={cg._interval_m(bounds, side):.3f}",
                    "keep-shapes",
                ]
                _, coast = cg._mapshaper(full, simplify, coast=raw)  # noqa: SLF001
            cg._write_coast(coast, GEO / res / "coast" / f"{self.code}.parquet")  # noqa: SLF001
        return len(raw.geoms)


# ── http ────────────────────────────────────────────────────────────────────


class CodeBody(BaseModel):
    code: str


class Piece(BaseModel):
    op: Literal["range", "box", "ring"]
    a: int | None = None
    b: int | None = None
    other: bool = False
    w: float | None = None
    s: float | None = None
    e: float | None = None
    n: float | None = None


class EditBody(CodeBody):
    value: bool  # True: the selection becomes coast, False: it becomes land
    items: list[Piece]


def _code(code: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9]{2,3}", code):
        raise LocalizedHTTPException(400, "not_country_code")
    return code.upper()


def _get(code: str) -> Outline:
    if _cur is None or _cur.code != _code(code):
        raise LocalizedHTTPException(409, "open_country")
    return _cur


def _stored(code: str) -> bool:
    return (GEO / "full" / "coast" / f"{code}.parquet").is_file()


def _state(o: Outline, changed: int = 0) -> dict:
    return {
        "changed": changed,
        "tagged": o.n_tagged,
        "undo": len(o.undo),
        "redo": len(o.redo),
        "stored": _stored(o.code),
    }


def _oneline(e: Exception) -> str:
    return (str(e).strip().splitlines() or [type(e).__name__])[0][:300]


@router.get("/countries")
def countries():
    d = GEO / "full" / "admin"
    return (
        [
            {"code": p.stem, "coast": (GEO / "full" / "coast" / p.name).is_file()}
            for p in sorted(d.glob("*.parquet"))
        ]
        if d.is_dir()
        else []
    )


@router.post("/open")
def open_country(body: CodeBody):
    global _cur  # noqa: PLW0603
    code = _code(body.code)
    with _lock:
        _cur = None  # free the previous country first
        try:
            o = Outline(code)
            unmatched = 0
            stored = GEO / "full" / "coast" / f"{code}.parquet"
            if stored.is_file():
                geom = gpd.read_parquet(stored).geometry.iloc[0]
                if geom is not None and not geom.is_empty:
                    unmatched = o.seed(geom)
        except HTTPException:
            raise
        except Exception as e:
            log.exception("Coast tagger could not open %s", code)
            raise LocalizedHTTPException(500, "open_failed", code=code, reason=_oneline(e)) from e
        _cur = o
        return {
            **_state(o),
            "vertices": len(o.x),
            "rings": len(o.rs) - 1,
            "unmatched": unmatched,
            "bounds": {
                "w": float(o.minx.min()),
                "s": float(o.miny.min()),
                "e": float(o.maxx.max()),
                "n": float(o.maxy.max()),
            },
        }


@router.get("/rings")
def rings(code: str):
    with _lock:
        return Response(
            _get(code).rs.astype("<i4").tobytes(), media_type="application/octet-stream"
        )


@router.get("/view")
def view(
    code: str,
    w: Annotated[float, Query()],
    s: Annotated[float, Query()],
    e: Annotated[float, Query()],
    n: Annotated[float, Query()],
    z: Annotated[float, Query()],
):
    with _lock:
        return Response(_get(code).view(w, s, e, n, z), media_type="application/octet-stream")


@router.post("/edit")
def edit(body: EditBody):
    with _lock:
        o = _get(body.code)
        ranges, edges = [], []
        for it in body.items:
            if it.op == "box":
                if None in {it.w, it.s, it.e, it.n}:
                    raise LocalizedHTTPException(400, "invalid_box")
                edges.append(o.box_edges(it.w, it.s, it.e, it.n))
                continue
            nodes = [it.a] if it.op == "ring" else [it.a, it.b]
            if any(v is None or not 0 <= v < len(o.x) for v in nodes):
                raise LocalizedHTTPException(400, "not_node")
            ranges += o.ring_edges(it.a) if it.op == "ring" else o.arc(it.a, it.b, it.other)
        return _state(o, o.apply(ranges, edges, int(body.value)))


@router.post("/undo")
def undo(body: CodeBody):
    with _lock:
        o = _get(body.code)
        return _state(o, int(o.undo_one()))


@router.post("/redo")
def redo(body: CodeBody):
    with _lock:
        o = _get(body.code)
        return _state(o, int(o.redo_one()))


@router.post("/save")
def save(body: CodeBody):
    with _lock:
        o = _get(body.code)
        try:
            lines = o.save()
        except HTTPException:
            raise
        except Exception as e:
            log.exception("Coast tagger could not save %s", o.code)
            raise LocalizedHTTPException(500, "save_failed", code=o.code, reason=_oneline(e)) from e
        return {"lines": lines}
