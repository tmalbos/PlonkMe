"""road_join.py — One road per ref: joins the many OSM ways of a road and turns dual carriageways into one centreline.
Rivers are joined the same way, grouped by name (see join_rivers).

1. Carriageways: among the one-way ways of a road, two stretches that run side by side are replaced by the line
   half-way between them.
2. Joining: ways with the same ref are merged where their ends touch (shared points appear once), and small gaps are
   closed with a straight piece to the closest part of that road.
Everything is vectorised over all roads at once; distances are in metres with one scale per road.
"""

import numpy as np
import shapely

MAX_SEPARATION = 80.0  # metres between two carriageways of the same road
MAX_GAP = 300.0  # metres: longer gaps of a ref stay open
_PARALLEL = 0.866  # cos(30 degrees)
_STEP = 0.0003  # degrees, ~30 m: vertex spacing while comparing carriageways
_M_LAT, _M_LON = 110_574.0, 111_320.0
_ONEWAY = frozenset({"yes", "1", "true", "-1"})


def _keys(
    refs: list, names: list, oneway: np.ndarray, drop: set
) -> tuple[np.ndarray, np.ndarray, list]:
    """(way, road) rows and, per road, its ref (None for roads known only by name, or not at all)."""
    way, road, road_ref = [], [], []
    ids: dict = {}
    for i, raw in enumerate(refs):
        keys = [("ref", r.strip()) for r in raw.split(";") if r.strip()]
        if keys:
            keys = [k for k in keys if k[1] not in drop]  # deleted roads
        else:
            keys = [("name", names[i])] if oneway[i] and names[i] else [("way", i)]
        for key in dict.fromkeys(keys):
            g = ids.get(key)
            if g is None:
                g = ids[key] = len(road_ref)
                road_ref.append(key[1] if key[0] == "ref" else None)
            way.append(i)
            road.append(g)
    return np.array(way), np.array(road), road_ref


def _centrelines(lines: np.ndarray, road: np.ndarray, scale: np.ndarray) -> tuple[list, list]:
    """One-way lines (lon/lat) -> (pieces, road of each piece) with side by side stretches collapsed into one."""
    order = np.argsort(road, kind="stable")
    roads, start = np.unique(road[order], return_inverse=True)
    merged = shapely.line_merge(shapely.multilinestrings(lines[order], indices=start))
    chains, owner = shapely.get_parts(merged, return_index=True)
    # the longest chain goes first: it is the one that stays
    by_length = np.argsort(-shapely.length(chains), kind="stable")
    chains, chain_road = chains[by_length], roads[owner[by_length]]

    lonlat, chain = shapely.get_coordinates(shapely.segmentize(chains, _STEP), return_index=True)
    n = len(lonlat)
    g = chain_road[chain]
    k = np.column_stack((scale[g], np.full(n, _M_LAT)))
    xy = lonlat * k
    same = chain[1:] == chain[:-1]
    step = np.where(same, np.linalg.norm(np.diff(xy, axis=0), axis=1), 0.0)
    arc = np.concatenate(([0.0], np.cumsum(step)))

    seg = np.flatnonzero(same)  # a segment is named after its first vertex
    d = xy[seg + 1] - xy[seg]
    length = np.linalg.norm(d, axis=1)
    seg, d, length = seg[length > 0], d[length > 0], length[length > 0]
    unit = d / length[:, None]
    tangent = np.zeros((n, 2))
    np.add.at(tangent, seg, unit)
    np.add.at(tangent, seg + 1, unit)
    norm = np.linalg.norm(tangent, axis=1)
    tangent /= np.where(norm > 0, norm, 1)[:, None]

    tree = shapely.STRtree(shapely.linestrings(np.stack((xy[seg], xy[seg + 1]), axis=1)))
    # a box query plus the numpy distance check below is much faster than GEOS "dwithin"
    v, s = tree.query(shapely.box(*(xy - MAX_SEPARATION).T, *(xy + MAX_SEPARATION).T))
    a = seg[s]
    dot = np.einsum("ij,ij->i", tangent[v], unit[s])
    # a chain can hold both directions (they meet at the ends): there the partner runs the opposite way
    keep = (g[v] == g[a]) & np.where(
        chain[v] == chain[a], dot < -_PARALLEL, np.abs(dot) > _PARALLEL
    )
    v, s, a = v[keep], s[keep], a[keep]
    t = np.einsum("ij,ij->i", xy[v] - xy[a], unit[s])
    foot = xy[a] + np.clip(t, 0, length[s])[:, None] * unit[s]
    dist = np.linalg.norm(xy[v] - foot, axis=1)
    # beside the segment, not ahead of its end (that is just the road going on)
    beside = np.abs(np.einsum("ij,ij->i", xy[v] - foot, unit[s])) <= np.maximum(2.0, 0.25 * dist)
    beside &= dist <= MAX_SEPARATION
    v, a, foot, dist = v[beside], a[beside], foot[beside], dist[beside]

    moved = lonlat.copy()
    covered = np.zeros(n, dtype=bool)
    for earlier in (False, True):  # an earlier partner wins over a later one
        pick = np.flatnonzero((a < v) == earlier)
        pick = pick[np.lexsort((dist[pick], v[pick]))]
        vertex, first = np.unique(v[pick], return_index=True)
        moved[vertex] = (xy[vertex] + foot[pick[first]]) / 2 / k[vertex]
        if earlier:
            covered[vertex] = True

    # keep the uncovered stretches, plus one covered vertex at each side to tie them to the centreline
    take = ~covered
    take[1:] |= ~covered[:-1] & same
    take[:-1] |= ~covered[1:] & same
    idx = np.flatnonzero(take)
    if not len(idx):
        return [], []
    cut = np.flatnonzero((np.diff(idx) != 1) | (chain[idx][1:] != chain[idx][:-1])) + 1
    pieces, piece_road = [], []
    for run in np.split(idx, cut):
        first, last = run[0], run[-1]
        if len(run) < 2:
            continue
        # a short stub hanging off the centreline, or a short bit starting and ending on it, is noise
        tied = int(covered[first]) + int(covered[last])
        if tied and arc[last] - arc[first] < tied * MAX_SEPARATION:
            continue
        pieces.append(shapely.linestrings(moved[run]))
        piece_road.append(g[first])
    if not pieces:
        return [], []
    return list(shapely.simplify(np.array(pieces, dtype=object), 1e-5)), piece_road


def _find(parent: list, i: int) -> int:
    while parent[i] != i:
        parent[i] = parent[parent[i]]
        i = parent[i]
    return i


def _bridge(pieces: np.ndarray, road: np.ndarray, scale: np.ndarray) -> tuple[list, list, list]:
    """Straight pieces closing the gaps of each road, their roads, and the connected component of every piece."""
    coords, owner = shapely.get_coordinates(pieces, return_index=True)
    first = np.flatnonzero(np.r_[True, owner[1:] != owner[:-1]])
    last = np.r_[first[1:], len(owner)] - 1
    ends = np.stack((coords[first], coords[last]), axis=1).reshape(-1, 2)
    end_piece = np.repeat(owner[first], 2)

    parent = list(range(len(pieces)))
    at: dict = {}
    for e, (xy, p) in enumerate(zip(ends.round(7).tolist(), end_piece.tolist(), strict=True)):
        at.setdefault((int(road[p]), *xy), []).append(e)
    loose = []
    for found in at.values():
        for e in found[1:]:
            parent[_find(parent, int(end_piece[e]))] = _find(parent, int(end_piece[found[0]]))
        if len(found) == 1:
            loose.append(found[0])

    new, new_road = [], []
    if loose:
        k = np.column_stack((scale[road[owner]], np.full(len(owner), _M_LAT)))
        metric = shapely.linestrings(coords * k, indices=owner)
        loose = np.array(loose)
        ek = np.column_stack((scale[road[end_piece[loose]]], np.full(len(loose), _M_LAT)))
        points = shapely.points(ends[loose] * ek)
        i, p = shapely.STRtree(metric).query(points, predicate="dwithin", distance=MAX_GAP)
        keep = (road[p] == road[end_piece[loose[i]]]) & (p != end_piece[loose[i]])
        i, p = i[keep], p[keep]
        links = shapely.shortest_line(points[i], metric[p])
        used = set()
        for c in np.argsort(shapely.length(links), kind="stable").tolist():
            e = int(loose[i[c]])
            here, there = _find(parent, int(end_piece[e])), _find(parent, int(p[c]))
            if here == there or e in used:
                continue
            used.add(e)
            parent[here] = there
            target = shapely.get_coordinates(links[c])[1] / ek[i[c]]
            new.append(shapely.linestrings([ends[e], target.round(7)]))
            new_road.append(road[end_piece[e]])
    return new, new_road, [_find(parent, i) for i in range(len(pieces))]


def _scale(geoms: np.ndarray, way: np.ndarray, road: np.ndarray) -> np.ndarray:
    """Metres per degree of longitude, one value per road."""
    mid_lat = (shapely.bounds(geoms)[:, 1] + shapely.bounds(geoms)[:, 3]) / 2
    return _M_LON * np.cos(np.radians(np.bincount(road, mid_lat[way]) / np.bincount(road)))


def _merge(
    pieces: list, piece_road: list, road_ref: list, scale: np.ndarray
) -> tuple[np.ndarray, np.ndarray, list]:
    """Close the gaps and merge the pieces of each road.
    Returns (one geometry per feature, the feature of every input piece, the road of every feature).
    """
    count = len(pieces)
    arr = np.array(pieces, dtype=object)
    links, link_road, component = _bridge(arr, np.array(piece_road), scale)
    # a ref is one road; anything only known by name is one road per connected part
    key_of = [
        (int(g), -1 if road_ref[g] is not None else c)
        for g, c in zip(piece_road, component, strict=True)
    ]
    feature: dict = {}
    index = [feature.setdefault(key, len(feature)) for key in key_of]
    if links:
        coords = shapely.get_coordinates(np.array(links, dtype=object)).reshape(-1, 4)
        at = {
            (int(piece_road[p]), *np.round(xy, 7)): index[p]
            for p in range(len(arr))
            for xy in shapely.get_coordinates(arr[p])[[0, -1]]
        }
        for line, g, xy in zip(links, link_road, coords, strict=True):
            index.append(at[int(g), *np.round(xy[:2], 7)])
            pieces.append(line)

    index = np.array(index)
    order = np.argsort(index, kind="stable")
    stacked = np.array(pieces, dtype=object)[order]
    joined = shapely.line_merge(shapely.multilinestrings(stacked, indices=index[order]))
    return joined, index[:count], [g for g, _c in feature]


def join_rivers(geoms: np.ndarray, names: list) -> tuple[np.ndarray, list]:
    """(one geometry per river, the input positions that make it).
    geoms are LineStrings. Ways with the same name that connect (or nearly do) are one river; namesakes that are
    apart stay apart. Unnamed ways pass through untouched.
    """
    names = [n.strip() for n in names]
    named = np.array([bool(n) for n in names], dtype=bool)
    some, rest = np.flatnonzero(named), np.flatnonzero(~named)
    joined, members = geoms[:0], []
    if len(some):
        ids: dict = {}
        group = np.array([ids.setdefault(names[i], len(ids)) for i in some])
        scale = _scale(geoms[some], np.arange(len(some)), group)
        joined, index, _groups = _merge(list(geoms[some]), list(group), [None] * len(ids), scale)
        members = [[] for _ in joined]
        for i, f in zip(some.tolist(), index.tolist(), strict=True):
            members[f].append(i)
    return np.concatenate((joined, geoms[rest])), members + [[int(i)] for i in rest]


def union(geoms: np.ndarray, members: list, ids: np.ndarray, groups: list) -> tuple:
    """Unions made by hand. Each group is a list of way ids: every feature holding one of them becomes one feature.
    No lines are added between them. ids = the way id of every position that members refers to.
    Returns (geometries, members, lead), lead[f] = the members of the feature picked first in union f.
    """
    holders: dict = {}
    for f, ways in enumerate(members):
        for w in ways:
            holders.setdefault(ids[w], []).append(f)
    parent = list(range(len(members)))
    first: dict[int, int] = {}  # root -> the feature picked first
    for group in groups:
        found = list(dict.fromkeys(f for x in group for f in holders.get(x, ())))
        if len(found) < 2:
            continue
        root = _find(parent, found[0])
        for f in found[1:]:
            parent[_find(parent, f)] = root
        first[root] = found[0]

    parts: dict[int, list[int]] = {}
    for f in range(len(members)):
        parts.setdefault(_find(parent, f), []).append(f)
    out, joined, lead = [], [], {}
    for root, found in parts.items():
        if len(found) == 1:
            out.append(geoms[found[0]])
            joined.append(members[found[0]])
            continue
        head = first[root]
        found.sort(key=lambda f: f != head)  # its ways go first, so it stays first in a later union
        lead[len(out)] = members[head]
        lines = shapely.get_parts(geoms[found])
        out.append(shapely.line_merge(shapely.multilinestrings(lines)))
        joined.append([w for f in found for w in members[f]])
    return np.array(out, dtype=object), joined, lead


def join(geoms: np.ndarray, cols: dict[str, list], drop: set) -> tuple[np.ndarray, list, list]:
    """(one geometry per road, the input positions that make it, its ref or None).
    geoms are LineStrings; cols must hold ref, name, oneway, highway and junction; drop = refs to leave out.
    Ways without a ref (and not a named one-way, which may be a dual carriageway) pass through untouched.
    """
    named = np.array(
        [
            bool(r.strip(" ;")) or (bool(n) and (o in _ONEWAY or h == "motorway"))
            for r, n, o, h in zip(
                cols["ref"], cols["name"], cols["oneway"], cols["highway"], strict=True
            )
        ],
        dtype=bool,
    )
    rest = np.flatnonzero(~named)
    some = np.flatnonzero(named)
    joined, members, refs = _join_named(
        geoms[some], {k: [v[i] for i in some] for k, v in cols.items()}, drop
    )
    return (
        np.concatenate((joined, geoms[rest])),
        [[int(some[i]) for i in m] for m in members] + [[int(i)] for i in rest],
        refs + [None] * len(rest),
    )


def _join_named(
    geoms: np.ndarray, cols: dict[str, list], drop: set
) -> tuple[np.ndarray, list, list]:
    if not len(geoms):
        return geoms, [], []
    oneway = np.array(
        [
            (o in _ONEWAY or (h == "motorway" and o != "no"))
            and j not in {"roundabout", "circular"}
            and not h.endswith("_link")
            for o, h, j in zip(cols["oneway"], cols["highway"], cols["junction"], strict=True)
        ],
        dtype=bool,
    )
    way, road, road_ref = _keys(cols["ref"], cols["name"], oneway, drop)
    if not len(way):
        return geoms[:0], [], []
    scale = _scale(geoms, way, road)

    named = np.array(
        [bool(r or n) for r, n in zip(cols["ref"], cols["name"], strict=True)], dtype=bool
    )
    dual = oneway[way] & named[way]
    pieces = list(geoms[way[~dual]])
    piece_road = list(road[~dual])
    if dual.any():
        lines, roads = _centrelines(geoms[way[dual]], road[dual], scale)
        pieces += lines
        piece_road += roads

    joined, _index, groups = _merge(pieces, piece_road, road_ref, scale)

    by_road: dict[int, list[int]] = {}
    for w, g in zip(way.tolist(), road.tolist(), strict=True):
        by_road.setdefault(g, []).append(w)
    return joined, [by_road[g] for g in groups], [road_ref[g] for g in groups]
