import gzip
import hashlib
import io
import json
import math
import mmap
import operator
import struct
from dataclasses import dataclass
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from heapq import heappop, heappush

import geopandas as gpd
import numpy as np
import pyarrow.parquet as pq
import shapely
from PIL import Image
from scipy.spatial import cKDTree
from shapely.affinity import translate
from shapely.geometry import box
from shapely.strtree import STRtree

EARTH_KM = 6371.0
KM_PER_DEGREE = EARTH_KM * math.pi / 180
WORLD_SCALE_KM = 1492.7
TILE_PIXELS = 256


@dataclass
class Country:
    code: str
    name: str
    geometry: object


def directory_entries(data):
    stream = iter(data)

    def varint():
        value = shift = 0
        for byte in stream:
            value |= (byte & 127) << shift
            if byte < 128:
                return value
            shift += 7
        msg = "Incomplete PMTiles directory"
        raise ValueError(msg)

    count = varint()
    ids = np.cumsum([varint() for _ in range(count)]).tolist()
    runs = [varint() for _ in range(count)]
    lengths = [varint() for _ in range(count)]
    offsets = []
    for index in range(count):
        encoded = varint()
        offsets.append(encoded - 1 if encoded else offsets[-1] + lengths[index - 1])
    return zip(ids, runs, lengths, offsets, strict=True)


def read_tiles(archive, zoom):
    if archive[:8] != b"PMTiles\x03" or archive[99] != 2:
        msg = "Expected a version 3 PMTiles archive of PNG coverage tiles"
        raise ValueError(msg)
    if not archive[100] <= zoom <= archive[101]:
        msg = f"Archive zoom range is {archive[100]}–{archive[101]}"
        raise ValueError(msg)
    if archive[97] not in {1, 2} or archive[98] not in {1, 2}:
        msg = "Unsupported PMTiles compression"
        raise ValueError(msg)
    root, root_size, _, _, leaves, _, tiles = struct.unpack_from("<7Q", archive, 8)
    first = (4**zoom - 1) // 3
    stop = first + 4**zoom

    def scan(offset, size):
        data = archive[offset : offset + size]
        if archive[97] == 2:
            data = gzip.decompress(data)
        for tile_id, run, length, position in directory_entries(data):
            if tile_id >= stop:
                break
            if run == 0:
                yield from scan(leaves + position, length)
            elif tile_id + run > first:
                data = archive[tiles + position : tiles + position + length]
                if archive[98] == 2:
                    data = gzip.decompress(data)
                for index in range(max(first, tile_id), min(stop, tile_id + run)):
                    yield index - first, data

    yield from scan(root, root_size)


def tile_xy(index, zoom):
    x = y = 0
    for level in range(zoom):
        step = 1 << level
        rx = (index >> 1) & 1
        ry = (index ^ rx) & 1
        if not ry:
            if rx:
                x, y = step - 1 - x, step - 1 - y
            x, y = y, x
        x += step * rx
        y += step * ry
        index >>= 2
    return x, y


SIMPLIFY_DEGREES = 0.005


def list_countries(path):
    rows = pq.read_table(path, columns=["code", "name"]).to_pylist()
    return sorted(rows, key=operator.itemgetter("name"))


def polygons(geometry):
    # twice: repairing a geometry can nest a multipolygon inside a collection
    parts = shapely.get_parts(shapely.get_parts(geometry))
    return [part for part in parts if part.geom_type == "Polygon" and not part.is_empty]


def in_range(geometry):
    """The geometry cut and moved inside -180..180: coverage tiles never go past the antimeridian."""
    west, _, east, _ = geometry.bounds
    if west >= -180 and east <= 180:
        return geometry
    return shapely.multipolygons(
        [
            part
            for turn in (-360, 0, 360)
            for part in polygons(
                translate(shapely.clip_by_rect(geometry, turn - 180, -90, turn + 180, 90), -turn)
            )
        ]
    )


def read_outlines(path, codes):
    """(code, name, full-resolution geometry) of just these countries, inside -180..180."""
    frame = gpd.read_parquet(
        path, columns=["code", "name", "geometry"], filters=[("code", "in", list(codes))]
    )
    for row in frame.itertuples(index=False):
        geometry = in_range(row.geometry)
        yield row.code, row.name, geometry


@lru_cache(maxsize=8)
def load_country(path, code):
    """The full outline, to tell which pixels are inside, and a light copy to search in."""
    rows = list(read_outlines(path, [code]))
    if not rows:
        raise KeyError(code)
    _, name, full = rows[0]
    light = shapely.multipolygons(
        polygons(shapely.make_valid(shapely.simplify(full, SIMPLIFY_DEGREES)))
    )
    shapely.prepare(full)
    shapely.prepare(light)
    return Country(code, name, light), full


@lru_cache(maxsize=1)
def part_boxes(path):
    frame = gpd.read_parquet(path, columns=["code", "geometry"])
    parts, rows = shapely.get_parts(frame.geometry.values, return_index=True)
    return STRtree(shapely.box(*shapely.bounds(parts).T)), frame["code"].to_numpy()[rows]


@lru_cache(maxsize=8)
def load_neighbors(path, code):
    tree, codes = part_boxes(path)
    west, south, east, north = shapely.bounds(shapely.get_parts(load_country(path, code)[1])).T
    near = shapely.box(west - 0.5, south - 0.5, east + 0.5, north + 0.5)
    found = set(codes[tree.query(near)[1]]) - {code}
    if not found:
        return []
    return [
        Country(other, name, shapely.simplify(geometry, SIMPLIFY_DEGREES))
        for other, name, geometry in read_outlines(path, found)
    ]


def mercator_lat(pixel, world_pixels):
    return np.degrees(np.arctan(np.sinh(np.pi * (1 - 2 * pixel / world_pixels))))


def index_countries(countries):
    parts, owners = [], []
    for index, country in enumerate(countries):
        pieces = shapely.get_parts(country.geometry)
        shapely.prepare(pieces)
        parts.extend(pieces)
        owners.extend([index] * len(pieces))
    return STRtree(parts), np.asarray(owners)


def tiles_under(geometry, zoom):
    """Which tiles of the zoom level touch the bounding box of any part of the geometry."""
    side = 1 << zoom
    west, south, east, north = shapely.bounds(shapely.get_parts(geometry)).T

    def column(lon):
        return np.clip(((lon + 180) / 360 * side).astype(int), 0, side - 1)

    def row(lat):
        y = (1 - np.arcsinh(np.tan(np.radians(np.clip(lat, -85.05, 85.05)))) / np.pi) / 2
        return np.clip((y * side).astype(int), 0, side - 1)

    wanted = np.zeros((side, side), dtype=bool)
    for x0, x1, y0, y1 in zip(column(west), column(east), row(north), row(south), strict=True):
        wanted[x0 : x1 + 1, y0 : y1 + 1] = True
    return wanted


def tile_indexes(x, y, zoom):
    """The inverse of tile_xy, for arrays: each tile's position within its zoom level."""
    x, y = x.astype(np.int64), y.astype(np.int64)
    index = np.zeros_like(x)
    for level in reversed(range(zoom)):
        step = 1 << level
        rx, ry = (x & step) > 0, (y & step) > 0
        index += (step * step) * np.where(rx, np.where(ry, 2, 3), np.where(ry, 1, 0))
        flip = ~ry & rx
        x, y = np.where(flip, step - 1 - x, x), np.where(flip, step - 1 - y, y)
        x, y = np.where(ry, x, y), np.where(ry, y, x)
        x, y = x & (step - 1), y & (step - 1)
    return index


def gather_coverage(archive, zoom, block, geometry):
    """One (lon, lat, weight, pixels, pixel lon, pixel lat) row per covered block of the country."""
    result = []
    world_pixels = TILE_PIXELS << zoom
    world_latitudes = mercator_lat(np.arange(world_pixels) + 0.5, world_pixels)
    latitude_weights = np.cos(np.radians(world_latitudes)) / 255
    latitude_edges = mercator_lat(np.arange((1 << zoom) + 1) * TILE_PIXELS, world_pixels)
    longitude_edges = np.linspace(-180, 180, (1 << zoom) + 1)
    cells_per_side = TILE_PIXELS // block
    wanted = set(tile_indexes(*np.nonzero(tiles_under(geometry, zoom)), zoom).tolist())
    shapely.prepare(geometry)

    def decode(tile):
        tile_id, data = tile
        x, y = tile_xy(tile_id, zoom)
        west, east = longitude_edges[x : x + 2]
        north, south = latitude_edges[y : y + 2]
        bounds = box(west, south, east, north)
        if not geometry.intersects(bounds):
            return None
        with Image.open(io.BytesIO(data)) as image:
            if image.size != (TILE_PIXELS, TILE_PIXELS):
                msg = f"Unexpected tile size at {zoom}/{x}/{y}: {image.size}"
                raise ValueError(msg)
            return y, west, east, bounds, np.asarray(image.convert("RGBA").getchannel("A"))

    tiles = [tile for tile in read_tiles(archive, zoom) if tile[0] in wanted]
    with ThreadPoolExecutor() as pool:  # decoding PNGs runs outside the GIL
        decoded = list(pool.map(decode, tiles))

    for tile in decoded:
        if tile is None:
            continue
        y, west, east, bounds, alpha = tile
        row, col = np.nonzero(alpha)
        if not len(row):
            continue
        lat = world_latitudes[y * TILE_PIXELS + row]
        lon = west + (col + 0.5) * ((east - west) / TILE_PIXELS)
        if not geometry.covers(bounds):
            inside = shapely.intersects_xy(geometry, lon, lat)
            if not inside.any():
                continue
            row, col, lat, lon = row[inside], col[inside], lat[inside], lon[inside]
        mass = alpha[row, col] * latitude_weights[y * TILE_PIXELS + row]
        group = (row // block) * cells_per_side + col // block
        totals = np.bincount(group, weights=mass)
        present = totals > 0
        counts = np.bincount(group)[present]
        sum_lon = np.bincount(group, weights=mass * lon)[present]
        sum_lat = np.bincount(group, weights=mass * lat)[present]
        totals = totals[present]
        # One real pixel per block: the centroid of a curved border road can fall well inside
        pixel = np.zeros(len(present), dtype=int)
        pixel[group] = np.arange(len(group))
        pixel = pixel[present]
        result.append(
            np.column_stack(
                (sum_lon / totals, sum_lat / totals, totals, counts, lon[pixel], lat[pixel])
            )
        )

    return np.concatenate(result) if result else np.empty((0, 6))


def country_samples(snapshot, path, code, *, block_pixels=16, border_buffer_km=2):
    """The country's covered blocks. Empty when it has none, or only what spills over its borders."""
    country, full = load_country(path, code)
    with snapshot.open("rb") as source:
        with mmap.mmap(source.fileno(), 0, access=mmap.ACCESS_READ) as archive:
            zoom = archive[101]
            data = gather_coverage(archive, zoom, block_pixels, full)
    if len(data):
        tree, owners = index_countries([country, *load_neighbors(path, code)])
        if not has_interior_coverage(0, country, data, border_buffer_km, zoom, tree, owners):
            return data[:0]
    return data


def unit_vectors(lon, lat):
    longitude, latitude = np.radians(lon), np.radians(lat)
    return np.stack(
        (
            np.cos(latitude) * np.cos(longitude),
            np.cos(latitude) * np.sin(longitude),
            np.sin(latitude),
        ),
        axis=-1,
    )


def has_interior_coverage(index, country, samples, margin_km, zoom, tree, owners) -> bool:
    """Whether any covered pixel is farther than the margin from every neighbor.

    Roads along a border are drawn a few pixels wide and spill into the other country.
    """
    latitude = math.cos(math.radians(country.geometry.representative_point().y))
    area_km2 = country.geometry.area * KM_PER_DEGREE**2 * latitude
    pixel_km = 360 * KM_PER_DEGREE * latitude / (TILE_PIXELS << zoom)
    margin_km = min(max(margin_km, 2 * pixel_km), math.sqrt(area_km2) / 5)
    if margin_km <= 0:
        return True

    # A neighbor is near a pixel when it holds the pixel or a point on the circles around it
    angles = np.linspace(0, 2 * np.pi, 16, endpoint=False)
    around_x = np.concatenate(([0], np.cos(angles), np.cos(angles) / 2))
    around_y = np.concatenate(([0], np.sin(angles), np.sin(angles) / 2))
    dy = margin_km / KM_PER_DEGREE
    heaviest_first = np.argsort(-samples[:, 2])
    for start in range(0, len(samples), 10_000):
        lon, lat = samples[heaviest_first[start : start + 10_000], 4:6].T
        dx = dy / np.maximum(0.01, np.cos(np.radians(lat)))
        pixel, part = tree.query(shapely.box(lon - dx, lat - dy, lon + dx, lat + dy))
        foreign = owners[part] != index
        pixel, part = pixel[foreign], part[foreign]
        near = np.zeros(len(lon), dtype=bool)
        for other in np.unique(part):
            check = pixel[part == other]
            check = check[~near[check]]
            near[check] = shapely.intersects_xy(
                tree.geometries[other],
                lon[check, None] + dx[check, None] * around_x,
                lat[check, None] + dy * around_y,
            ).any(axis=1)
        if not near.all():
            return True
    return False


class ExpectedScore:
    def __init__(self, samples, scale_km) -> None:
        self.locations = unit_vectors(samples[:, 0], samples[:, 1])
        self.weights = samples[:, 2] / samples[:, 2].sum()
        self.decay = 1 / scale_km

    def evaluate(self, coordinates, radius=0):
        center = unit_vectors(*coordinates)
        cosine = np.clip(self.locations @ center, -1, 1)
        distance = EARTH_KM * np.arccos(cosine)
        smooth = 5000 * np.exp(-self.decay * distance)
        score = float(np.sum(self.weights * np.floor(smooth + 0.5)))
        if radius == 0:
            return score, score

        closest_score = np.minimum(5000, smooth * math.exp(self.decay * radius))
        triangle_bound = np.sum(self.weights * np.floor(closest_score + 0.5))
        near = distance + radius < math.pi * EARTH_KM / 2
        sine = np.sqrt(np.maximum(0, 1 - cosine**2))
        gradient_weights = np.divide(
            self.weights * self.decay * smooth,
            sine,
            out=np.zeros_like(sine),
            where=near & (sine > 1e-12),
        )
        gradient = gradient_weights @ self.locations
        gradient -= np.dot(gradient, center) * center
        curvature = self.decay**2 * np.sum(self.weights * closest_score * near)
        smooth_bound = (
            np.sum(self.weights * np.where(near, smooth, closest_score))
            + np.linalg.norm(gradient) * radius
            + curvature * radius**2 / 2
            + 0.5
        )
        return score, float(min(triangle_bound, smooth_bound) + 1e-6)


def best_hedge(samples, scale_km, tolerance):
    """The point of the world, land or sea, with the best expected score."""
    objective = ExpectedScore(samples, scale_km)
    centroid = np.einsum("i,ij->j", objective.weights, objective.locations)
    best = (
        math.degrees(math.atan2(centroid[1], centroid[0])),
        math.degrees(math.atan2(centroid[2], math.hypot(*centroid[:2]))),
    )
    score, _ = objective.evaluate(best)

    def consider(coordinates, candidate_score=None) -> None:
        nonlocal best, score
        if candidate_score is None:
            candidate_score, _ = objective.evaluate(coordinates)
        if candidate_score > score:
            best, score = coordinates, candidate_score

    queue = []
    pruned_bound = score

    def check_cell(bounds) -> None:
        nonlocal pruned_bound
        west, south, east, north = bounds
        center = ((west + east) / 2, (south + north) / 2)
        nearest_equator = max(south, -north, 0)
        radius = (
            KM_PER_DEGREE
            * math.hypot(north - south, (east - west) * math.cos(math.radians(nearest_equator)))
            / 2
        )
        candidate_score, upper = objective.evaluate(center, radius)
        consider(center, candidate_score)
        if upper > score + tolerance:
            heappush(queue, (-upper, bounds))
        else:
            pruned_bound = max(pruned_bound, upper)

    span = 12
    for x in range(-180, 180, span):
        for y in range(-90, 90, span):
            check_cell((x, y, x + span, y + span))

    while queue and -queue[0][0] > score + tolerance:
        _, (west, south, east, north) = heappop(queue)
        x = (west + east) / 2
        y = (south + north) / 2
        if (east - west) * math.cos(math.radians(y)) > north - south:
            check_cell((west, south, x, north))
            check_cell((x, south, east, north))
        else:
            check_cell((west, south, east, y))
            check_cell((west, y, east, north))

    for step_km in (20, 10, 5, 2, 1, 0.5, 0.2, 0.1, 0.05):
        for _ in range(4):
            start = best
            dy = step_km / KM_PER_DEGREE
            dx = dy / max(0.01, math.cos(math.radians(start[1])))
            for i, j in ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)):
                candidate = ((start[0] + dx * i + 180) % 360 - 180, start[1] + dy * j)
                if abs(candidate[1]) <= 90:
                    consider(candidate)
            if start == best:
                break

    upper = max(score, pruned_bound, -queue[0][0] if queue else score)
    return best, score, upper - score


def view_bounds(geometries):
    """[west, south, east, north] to show these countries, leaving out what lies across the antimeridian."""
    parts = shapely.get_parts(geometries)
    bounds = shapely.bounds(parts)
    middles = (bounds[:, 0] + bounds[:, 2]) / 2
    near = bounds[np.abs(middles - middles[np.argmax(shapely.area(parts))]) < 180]
    return [*near[:, :2].min(axis=0).tolist(), *near[:, 2:].max(axis=0).tolist()]


_hedge_cache = {}


def load_hedges(path) -> None:
    """Bring back the hedge points kept by save_hedges."""
    if path.is_file():
        for digest, scale, tolerance, result in json.loads(path.read_text(encoding="utf-8")):
            _hedge_cache.setdefault((bytes.fromhex(digest), scale, tolerance), (tuple(result[0]), *result[1:]))


def save_hedges(path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [(digest.hex(), scale, tolerance, result) for (digest, scale, tolerance), result in _hedge_cache.items()]
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows), encoding="utf-8")
    tmp.replace(path)


def cached_hedge(samples, scale_km, tolerance):
    """best_hedge, remembered for the same samples and weights."""
    key = (hashlib.sha1(samples.tobytes()).digest(), scale_km, tolerance)
    if key not in _hedge_cache:
        _hedge_cache[key] = best_hedge(samples, scale_km, tolerance)
    return _hedge_cache[key]


def hedge_feature(
    code, path, codes, data, *, regions=None, score_scale_km=WORLD_SCALE_KM, score_tolerance=0.75
):
    """The hedge of one country, or of several combined.

    regions: {code: (names, geometry)} of the countries narrowed to some of their divisions.
    """
    names, geometries = [], []
    for each in codes:
        country, full = load_country(path, each)
        divisions = (regions or {}).get(each)
        names.append(f"{country.name} ({divisions[0]})" if divisions else country.name)
        geometries.append(divisions[1] if divisions else full)
    name = " + ".join(names)
    coordinates, score, _ = cached_hedge(data, score_scale_km, score_tolerance)
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": list(coordinates)},
        "properties": {
            "code": code,
            "name": name,
            "mean_score": round(score, 4),
            "bounds": view_bounds(geometries),
        },
    }


TILE_DEGREES = 15


def clue_hedges(data, clues, *, score_scale_km=WORLD_SCALE_KM, score_tolerance=0.75):
    """One hedge per stain of every clue, plus one for when none of them is seen.

    clues: [[(name, [(geometry, chance of seeing it inside)])]], a list of stains per clue.
    """
    lon, lat, weights = data[:, 4], data[:, 5], data[:, 2]
    unseen = np.ones(len(data))
    outcomes = []
    for clue_index, stains in enumerate(clues):
        seen = np.zeros(len(data))
        for name, areas in stains:
            chance = np.zeros(len(data))
            shapes = []
            for shade, (geometry, inside) in enumerate(areas):
                geometry = in_range(shapely.make_valid(geometry))
                shapely.prepare(geometry)
                chance[shapely.intersects_xy(geometry, lon, lat)] = inside
                shapes.append((shade, geometry))
            seen = np.maximum(seen, chance)
            outcomes.append((clue_index, name, chance, shapes))
        unseen *= 1 - seen
    outcomes.append((None, None, unseen, []))

    features = []
    for clue_index, name, chance, shapes in outcomes:
        mass = weights * chance
        if not mass.sum():
            continue
        coordinates, score, _ = cached_hedge(
            np.column_stack((data[:, :2], mass))[mass > 0], score_scale_km, score_tolerance
        )
        properties = {
            "clue": clue_index,
            "name": name,
            "mean_score": round(score, 1),
            "hedge": len([f for f in features if f["geometry"]["type"] == "Point"]),
        }
        features.extend(
            {
                "type": "Feature",
                "geometry": json.loads(shapely.to_geojson(shapely.simplify(geometry, 0.01))),
                "properties": {**properties, "shade": shade},
            }
            for shade, geometry in shapes
        )
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": list(coordinates)},
                "properties": properties,
            }
        )
    return {"type": "FeatureCollection", "features": features}


def nearest_scores(vectors, centers, scale_km):
    chord, labels = cKDTree(centers).query(vectors, workers=-1 if len(vectors) > 20000 else 1)
    distance = 2 * EARTH_KM * np.arcsin(np.minimum(1, chord / 2))
    return labels, np.floor(5000 * np.exp(-distance / scale_km) + 0.5)


def cell_means(labels, scores, weights, count):
    totals = np.bincount(labels, weights=weights, minlength=count)
    sums = np.bincount(labels, weights=weights * scores, minlength=count)
    return np.divide(sums, totals, out=np.full(count, np.inf), where=totals > 0)


def lon_lat(vectors):
    x, y, z = vectors.T
    return np.degrees(np.arctan2(y, x)), np.degrees(np.arctan2(z, np.hypot(x, y)))


def refine_centers(vectors, weights, centers, scale_km, iterations=20):
    centers = centers.copy()
    for _ in range(iterations):
        labels, scores = nearest_scores(vectors, centers, scale_km)
        cosine = np.einsum("ij,ij->i", vectors, centers[labels])
        sine = np.maximum(np.sqrt(np.maximum(0, 1 - cosine**2)), 5 / EARTH_KM)
        pull = weights * np.maximum(scores, 1e-9) / sine
        moved = np.column_stack(
            [
                np.bincount(labels, weights=pull * vectors[:, axis], minlength=len(centers))
                for axis in range(3)
            ]
        )
        length = np.linalg.norm(moved, axis=1)
        moved = np.where(length[:, None] > 0, moved / np.maximum(length, 1e-300)[:, None], centers)
        cosine = np.clip(np.einsum("ij,ij->i", vectors, moved[labels]), -1, 1)
        new_scores = np.floor(5000 * np.exp(-EARTH_KM * np.arccos(cosine) / scale_km) + 0.5)
        gain = cell_means(labels, new_scores, weights, len(centers)) - cell_means(
            labels, scores, weights, len(centers)
        )
        better = np.nan_to_num(gain) > 0.5
        if not better.any():
            break
        centers[better] = moved[better]
    return centers


def fewest_centers(vectors, weights, centers, target, scale_km):
    """Add hedges where the most points are lost until the overall average reaches the target, then trim."""
    while True:
        labels, scores = nearest_scores(vectors, centers, scale_km)
        if np.average(scores, weights=weights) >= target:
            break
        loss = weights * (5000 - scores)
        totals = np.bincount(labels, weights=loss, minlength=len(centers))
        cells = np.argsort(-totals)[: max(1, len(centers) // 8)]
        cells = cells[totals[cells] > 0]
        order = np.lexsort((loss, labels))
        worst = order[np.searchsorted(labels[order], cells, side="right") - 1]
        centers = np.concatenate((centers, vectors[worst]))
        centers = refine_centers(vectors, weights, centers, scale_km)
    while len(centers) > 1:
        labels, _ = nearest_scores(vectors, centers, scale_km)
        smallest = np.argsort(np.bincount(labels, weights=weights, minlength=len(centers)))[:5]
        for index in smallest:
            trial = refine_centers(vectors, weights, np.delete(centers, index, axis=0), scale_km)
            _, scores = nearest_scores(vectors, trial, scale_km)
            if np.average(scores, weights=weights) >= target:
                centers = trial
                break
        else:
            break
    return centers


def clip_half_plane(polygon, a, b, c):
    side = a + b * polygon[:, 0] + c * polygon[:, 1]
    result = []
    for i, point in enumerate(polygon):
        j = (i + 1) % len(polygon)
        if side[i] >= 0:
            result.append(point)
        if (side[i] >= 0) != (side[j] >= 0):
            result.append(point + (polygon[j] - point) * side[i] / (side[i] - side[j]))
    return np.asarray(result).reshape(-1, 2)


def voronoi_areas(geometry, centers):
    """Each center's part of the geometry. In a gnomonic projection the borders between centers are straight."""
    pieces = [[] for _ in centers]
    west, south, east, north = geometry.bounds
    for x in (
        np.arange(math.floor(west / TILE_DEGREES), math.ceil(east / TILE_DEGREES)) * TILE_DEGREES
    ):
        for y in (
            np.arange(math.floor(south / TILE_DEGREES), math.ceil(north / TILE_DEGREES))
            * TILE_DEGREES
        ):
            piece = geometry.intersection(box(x, y, x + TILE_DEGREES, y + TILE_DEGREES))
            if piece.is_empty or not piece.area:
                continue
            lon0, lat0 = x + TILE_DEGREES / 2, y + TILE_DEGREES / 2
            middle = unit_vectors(lon0, lat0)
            right = np.array([-math.sin(math.radians(lon0)), math.cos(math.radians(lon0)), 0])
            up = np.cross(middle, right)
            corners = unit_vectors(
                np.array([x, x + TILE_DEGREES, x, x + TILE_DEGREES]),
                np.array([y, y, y + TILE_DEGREES, y + TILE_DEGREES]),
            )
            radius = np.arccos(np.clip(corners @ middle, -1, 1)).max()
            angles = np.arccos(np.clip(centers @ middle, -1, 1))
            candidates = np.flatnonzero(angles <= angles.min() + 2 * radius)
            if len(candidates) == 1:
                pieces[candidates[0]].append(piece)
                continue

            def project(points, middle=middle, right=right, up=up):
                vectors = unit_vectors(points[:, 0], points[:, 1])
                return (
                    np.column_stack((vectors @ right, vectors @ up)) / (vectors @ middle)[:, None]
                )

            def unproject(points, middle=middle, right=right, up=up, lon0=lon0):
                vectors = middle + points[:, :1] * right + points[:, 1:] * up
                lon, lat = lon_lat(vectors / np.linalg.norm(vectors, axis=1)[:, None])
                return np.column_stack((lon0 + (lon - lon0 + 180) % 360 - 180, lat))

            flat = shapely.make_valid(shapely.transform(shapely.segmentize(piece, 0.5), project))
            x0, y0, x1, y1 = flat.bounds
            for index in candidates:
                a = centers[index]
                cell = np.array(
                    [
                        (x0 - 0.01, y0 - 0.01),
                        (x1 + 0.01, y0 - 0.01),
                        (x1 + 0.01, y1 + 0.01),
                        (x0 - 0.01, y1 + 0.01),
                    ]
                )
                cosines = centers[candidates] @ a
                for position in np.argsort(-cosines):
                    other = candidates[position]
                    if other == index:
                        continue
                    vertices = middle + cell[:, :1] * right + cell[:, 1:] * up
                    reach = np.arccos(
                        np.clip(vertices @ a / np.linalg.norm(vertices, axis=1), -1, 1)
                    ).max()
                    if math.acos(min(1, max(-1, cosines[position]))) > 2 * reach:
                        break
                    normal = a - centers[other]
                    cell = clip_half_plane(cell, middle @ normal, right @ normal, up @ normal)
                    if len(cell) < 3:
                        break
                if len(cell) < 3:
                    continue
                part = flat.intersection(shapely.segmentize(shapely.Polygon(cell), 0.01))
                if not part.is_empty:
                    pieces[index].append(shapely.make_valid(shapely.transform(part, unproject)))
    areas = []
    for parts in pieces:
        polygons = [
            p for p in shapely.get_parts(shapely.get_parts(parts)) if p.geom_type == "Polygon"
        ]
        areas.append(shapely.union_all(polygons, grid_size=1e-6))
    return areas


def target_areas(path, code, data, target, *, score_scale_km=WORLD_SCALE_KM):
    """The fewest (heuristically) hedges such that the country averages at least `target` points."""
    country = load_country(path, code)[0]
    geometry = country.geometry
    vectors = unit_vectors(data[:, 0], data[:, 1])
    weights = data[:, 2]
    coordinates, score, _ = best_hedge(data, score_scale_km, 0.75)
    centers = unit_vectors(*coordinates)[None, :]
    if score < target:
        centers = fewest_centers(vectors, weights, centers, target, score_scale_km)
    labels, scores = nearest_scores(vectors, centers, score_scale_km)
    means = cell_means(labels, scores, weights, len(centers))
    used = np.flatnonzero(np.isfinite(means))
    centers, means = centers[used], means[used]
    areas = [geometry] if len(centers) == 1 else voronoi_areas(geometry, centers)
    areas = shapely.coverage_simplify(areas, 0.01)
    features = []
    for index, (lon, lat, area, mean) in enumerate(
        zip(*lon_lat(centers), areas, means, strict=True)
    ):
        properties = {
            "code": code,
            "name": country.name,
            "index": index,
            "mean_score": round(float(mean), 1),
        }
        features.extend(
            {"type": "Feature", "geometry": shape, "properties": properties}
            for shape in (
                json.loads(shapely.to_geojson(area)),
                {"type": "Point", "coordinates": [float(lon), float(lat)]},
            )
        )
    average = round(float(np.average(scores, weights=weights)), 1)
    return {"type": "FeatureCollection", "features": features, "mean_score": average}
