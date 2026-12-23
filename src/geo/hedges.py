import gzip
import io
import json
import math
import mmap
import struct
import threading
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from heapq import heappop, heappush
from itertools import starmap

import geopandas as gpd
import numpy as np
import shapely
from PIL import Image
from scipy.spatial import cKDTree
from shapely.geometry import Point, box
from shapely.ops import nearest_points
from shapely.strtree import STRtree

EARTH_KM = 6371.0
KM_PER_DEGREE = EARTH_KM * math.pi / 180
WORLD_SCALE_KM = 1492.7
TILE_PIXELS = 256
BOUNDARIES_FILE = "ne_10m_admin_0_map_units.zip"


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


def load_countries(path):
    columns = ["ADMIN", "GEOUNIT", "GU_A3", "ISO_A2_EH"]
    frame = gpd.read_file(path, columns=columns).to_crs(4326)
    groups = defaultdict(list)
    for row in frame.itertuples(index=False):
        code = row.ISO_A2_EH if len(row.ISO_A2_EH) == 2 else row.GU_A3
        groups[code].append(row)
    countries = []
    for code, rows in sorted(groups.items()):
        name = rows[0].ADMIN if len(rows) > 1 else rows[0].GEOUNIT
        geometry = shapely.union_all([shapely.make_valid(row.geometry) for row in rows])
        parts = [part for part in shapely.get_parts(geometry) if part.geom_type == "Polygon"]
        if parts:
            geometry = parts[0] if len(parts) == 1 else shapely.multipolygons(parts)
            shapely.prepare(geometry)
            countries.append(Country(code, name, geometry))
    return countries


def mercator_lat(pixel, world_pixels):
    return np.degrees(np.arctan(np.sinh(np.pi * (1 - 2 * pixel / world_pixels))))


def index_countries(countries):
    parts, owners = [], []
    for index, country in enumerate(countries):
        pieces = shapely.get_parts(country.geometry)
        parts.extend(pieces)
        owners.extend([index] * len(pieces))
    return STRtree(parts), np.asarray(owners)


def gather_coverage(archive, zoom, block, countries):
    tree, owners = index_countries(countries)
    result = defaultdict(list)
    world_pixels = TILE_PIXELS << zoom
    world_latitudes = mercator_lat(np.arange(world_pixels) + 0.5, world_pixels)
    latitude_weights = np.cos(np.radians(world_latitudes)) / 255
    latitude_edges = mercator_lat(np.arange((1 << zoom) + 1) * TILE_PIXELS, world_pixels)
    longitude_edges = np.linspace(-180, 180, (1 << zoom) + 1)
    cells_per_side = TILE_PIXELS // block

    for tile_id, data in read_tiles(archive, zoom):
        x, y = tile_xy(tile_id, zoom)
        west, east = longitude_edges[x : x + 2]
        north, south = latitude_edges[y : y + 2]
        bounds = box(west, south, east, north)
        matches = np.unique(owners[tree.query(bounds)])
        if not len(matches):
            continue

        with Image.open(io.BytesIO(data)) as tile:
            if tile.size != (TILE_PIXELS, TILE_PIXELS):
                msg = f"Unexpected tile size at {zoom}/{x}/{y}: {tile.size}"
                raise ValueError(msg)
            alpha = np.asarray(tile.convert("RGBA").getchannel("A"))
        row, col = np.nonzero(alpha)
        if not len(row):
            continue
        lat = world_latitudes[y * TILE_PIXELS + row]
        lon = west + (col + 0.5) * ((east - west) / TILE_PIXELS)
        weight = alpha[row, col] * latitude_weights[y * TILE_PIXELS + row]
        cells = (row // block) * cells_per_side + col // block
        assigned = np.zeros(len(row), dtype=bool)

        for index in matches:
            country = countries[index]
            free = np.flatnonzero(~assigned)
            if not len(free):
                break
            if country.geometry.covers(bounds):
                selection = free
            else:
                selection = free[shapely.intersects_xy(country.geometry, lon[free], lat[free])]
                if not len(selection):
                    continue
            assigned[selection] = True
            group, mass = cells[selection], weight[selection]
            totals = np.bincount(group, weights=mass)
            present = totals > 0
            counts = np.bincount(group)[present]
            sum_lon = np.bincount(group, weights=mass * lon[selection])[present]
            sum_lat = np.bincount(group, weights=mass * lat[selection])[present]
            totals = totals[present]
            samples = np.column_stack((sum_lon / totals, sum_lat / totals, totals, counts))
            result[country.code].append(samples)

    return {code: np.concatenate(chunks) for code, chunks in result.items()}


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


def has_interior_coverage(index, country, samples, margin_km, tree, owners):
    latitude = country.geometry.representative_point().y
    area_km2 = country.geometry.area * KM_PER_DEGREE**2 * math.cos(math.radians(latitude))
    margin_km = min(margin_km, math.sqrt(area_km2) / 5)
    if margin_km <= 0:
        return True

    def away_from_neighbors(lon, lat) -> bool:
        cosine = max(0.01, math.cos(math.radians(lat)))
        dy = margin_km / KM_PER_DEGREE
        dx = dy / cosine
        point = Point(lon, lat)
        area = box(lon - dx, lat - dy, lon + dx, lat + dy)
        for other in tree.query(area):
            if owners[other] != index:
                neighbor = nearest_points(point, tree.geometries[other])[1]
                distance = KM_PER_DEGREE * math.hypot((lon - neighbor.x) * cosine, lat - neighbor.y)
                if distance < margin_km:
                    return False
        return True

    largest = int(np.argmax(samples[:, 2]))
    if away_from_neighbors(*samples[largest, :2]):
        return True
    return any(starmap(away_from_neighbors, samples[:, :2]))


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


def best_hedge(country, samples, scale_km, tolerance):
    objective = ExpectedScore(samples, scale_km)
    geometry = country.geometry
    centroid = np.einsum("i,ij->j", objective.weights, objective.locations)
    seed = Point(
        math.degrees(math.atan2(centroid[1], centroid[0])),
        math.degrees(math.atan2(centroid[2], math.hypot(*centroid[:2]))),
    )
    if not geometry.covers(seed):
        seed = nearest_points(geometry, seed)[0]
        if not geometry.covers(seed):
            seed = geometry.representative_point()
    best = (seed.x, seed.y)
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
        cell = box(*bounds)
        if not geometry.intersects(cell):
            return
        center = ((west + east) / 2, (south + north) / 2)
        nearest_equator = max(south, -north, 0)
        radius = (
            KM_PER_DEGREE
            * math.hypot(north - south, (east - west) * math.cos(math.radians(nearest_equator)))
            / 2
        )
        candidate_score, upper = objective.evaluate(center, radius)
        if shapely.intersects_xy(geometry, *center):
            consider(center, candidate_score)
        elif upper > score + tolerance:
            point = geometry.intersection(cell).representative_point()
            if not point.is_empty:
                consider((point.x, point.y))
        if upper > score + tolerance:
            heappush(queue, (-upper, bounds))
        else:
            pruned_bound = max(pruned_bound, upper)

    span = 12
    starts = set()
    for part in shapely.get_parts(geometry):
        west, south, east, north = part.bounds
        for x in range(math.floor(west / span), math.ceil(east / span)):
            starts.update(
                (x * span, max(-90, y * span), (x + 1) * span, min(90, (y + 1) * span))
                for y in range(math.floor(south / span), math.ceil(north / span))
            )
    for bounds in sorted(starts):
        check_cell(bounds)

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
                if shapely.intersects_xy(geometry, *candidate):
                    consider(candidate)
            if start == best:
                break

    upper = max(score, pruned_bound, -queue[0][0] if queue else score)
    return best, score, upper - score


_countries_lock = threading.Lock()


def cached_countries(path):
    with _countries_lock:
        return load_cached_countries(path)


@lru_cache(maxsize=1)
def load_cached_countries(path):
    return {country.code: country for country in load_countries(path)}


def combine_hedges(
    samples_file, boundaries, codes, *, score_scale_km=WORLD_SCALE_KM, score_tolerance=0.75
):
    countries = cached_countries(boundaries)
    with np.load(samples_file) as samples:
        data = np.concatenate([samples[code] for code in codes])
    geometry = shapely.union_all([countries[code].geometry for code in codes])
    shapely.prepare(geometry)
    name = " + ".join(countries[code].name for code in codes)
    region = Country("+".join(codes), name, geometry)
    coordinates, score, _ = best_hedge(region, data, score_scale_km, score_tolerance)
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": list(coordinates)},
        "properties": {"code": region.code, "name": name, "mean_score": round(score, 4)},
    }


def build_hedges(
    snapshot,
    boundaries,
    *,
    samples_file=None,
    block_pixels=16,
    score_scale_km=WORLD_SCALE_KM,
    score_tolerance=0.75,
    border_buffer_km=2,
):
    countries = load_countries(boundaries)
    with snapshot.open("rb") as source:
        with mmap.mmap(source.fileno(), 0, access=mmap.ACCESS_READ) as archive:
            zoom = archive[101]
            samples = gather_coverage(archive, zoom, block_pixels, countries)
    if samples_file:
        partial = samples_file.with_suffix(".tmp.npz")
        np.savez_compressed(partial, **samples)
        partial.replace(samples_file)
    tree, owners = index_countries(countries)
    features, no_coverage, border_only = [], [], []
    for index, country in sorted(enumerate(countries), key=lambda item: item[1].name):
        data = samples.get(country.code)
        if data is None:
            no_coverage.append({"code": country.code, "name": country.name})
            continue
        if not has_interior_coverage(index, country, data, border_buffer_km, tree, owners):
            border_only.append({"code": country.code, "name": country.name})
            continue
        coordinates, score, gap = best_hedge(country, data, score_scale_km, score_tolerance)
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": list(coordinates)},
                "properties": {
                    "code": country.code,
                    "name": country.name,
                    "mean_score": round(score, 4),
                    "search_gap_points": math.ceil(gap * 1000) / 1000,
                    "coverage_pixels": int(data[:, 3].sum()),
                },
            }
        )
    return {
        "type": "FeatureCollection",
        "snapshot": snapshot.stem.removeprefix("street-view-"),
        "coverage_zoom": zoom,
        "block_pixels": block_pixels,
        "score_scale_km": score_scale_km,
        "scoring": "floor(5000 * exp(-great_circle_distance_km / score_scale_km) + 0.5)",
        "coverage_weights": "Pixel alpha times cosine of latitude, grouped by weighted centroid within each country.",
        "features": features,
        "without_coverage": no_coverage,
        "border_only": border_only,
        "border_buffer_km": border_buffer_km,
    }


NEIGHBOR_CENTERS = 12
TILE_DEGREES = 15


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


def refine_centers(geometry, vectors, weights, centers, scale_km, iterations=20):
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
        better[better] = shapely.intersects_xy(geometry, *lon_lat(moved[better]))
        if not better.any():
            break
        centers[better] = moved[better]
    return centers


def split_until(geometry, vectors, weights, centers, target, scale_km):
    while True:
        labels, scores = nearest_scores(vectors, centers, scale_km)
        failing = np.flatnonzero(cell_means(labels, scores, weights, len(centers)) < target)
        if not len(failing):
            return centers, labels
        loss = weights * (5000 - scores)
        order = np.lexsort((loss, labels))
        worst = order[np.searchsorted(labels[order], failing, side="right") - 1]
        centers = np.concatenate((centers, vectors[worst]))
        centers = refine_centers(geometry, vectors, weights, centers, scale_km)


def remove_centers(geometry, vectors, weights, centers, labels, target, scale_km):
    centers = centers.copy()
    alive = np.ones(len(centers), dtype=bool)
    order = np.argsort(labels, kind="stable")
    members = np.split(order, np.searchsorted(labels[order], np.arange(1, len(centers))))
    removed = True
    while removed:
        removed = False
        for index in np.argsort([weights[m].sum() for m in members]):
            if not alive[index] or alive.sum() == 1:
                continue
            others = np.flatnonzero(alive)
            others = others[others != index]
            near = others[np.argsort(-(centers[others] @ centers[index]))[:NEIGHBOR_CENTERS]]
            local = np.concatenate([members[i] for i in (index, *near)])
            trial = refine_centers(
                geometry, vectors[local], weights[local], centers[near], scale_km, 8
            )
            owner, scores = nearest_scores(vectors[local], trial, scale_km)
            if cell_means(owner, scores, weights[local], len(near)).min() < target:
                continue
            centers[near] = trial
            for position, center in enumerate(near):
                members[center] = local[owner == position]
            members[index] = local[:0]
            alive[index] = False
            removed = True
    return centers[alive]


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


def target_areas(samples_file, boundaries, code, target, *, score_scale_km=WORLD_SCALE_KM):
    """The fewest (heuristically) hedges such that every area averages at least `target` points."""
    country = cached_countries(boundaries)[code]
    with np.load(samples_file) as samples:
        data = samples[code]
    geometry = country.geometry
    vectors = unit_vectors(data[:, 0], data[:, 1])
    weights = data[:, 2]
    coordinates, score, _ = best_hedge(country, data, score_scale_km, 0.75)
    centers = unit_vectors(*coordinates)[None, :]
    if score < target:
        centers, labels = split_until(geometry, vectors, weights, centers, target, score_scale_km)
        centers = remove_centers(
            geometry, vectors, weights, centers, labels, target, score_scale_km
        )
        centers, _ = split_until(geometry, vectors, weights, centers, target, score_scale_km)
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
    return {"type": "FeatureCollection", "features": features}
