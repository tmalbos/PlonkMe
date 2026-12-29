"""coach.py — Which regional clues of a country to learn next, and what each one adds.

The model: inside its area, a learned clue is seen as often as its frequency says (times the shade of
the stain). Seeing one, the player guesses its hedge point; seeing several, the hedge point of where
they overlap; seeing none, the country's. A lesson is one part of a clue: a map-only clue has one per
named area, any other clue has just one.

Lessons come in order of how often they would help and how easy they are, not of what they add: each one
that adds something is taken until the goal is reached. The player's rounds tilt that order (see
diagnosis.habits): regions and areas where they lose more come first, national clues weigh as much as
how often they leave the country, and the more clues they miss, the more ease counts.
"""

import math
from dataclasses import dataclass
from functools import cached_property

import numpy as np
import shapely
import shapely.geometry

from src.analysis.scoring import dist_to_score
from src.geo.hedges import EARTH_KM, WORLD_SCALE_KM, cached_hedge, in_range, unit_vectors
from src.geo.local_geo import area_types

MAX_SAMPLES = 20_000
MAX_STEPS = 60
MIN_GAIN = 1  # points a lesson has to add
TOLERANCE = 0.75  # points a hedge may be short of the best one, as in the Hedge map
SAME_AREA = 0.95  # areas sharing this much of their coverage are one area, with one hedge point
PAIR_GAIN = 50  # points an overlap needs over its best clue to be worth its own hedge point


def goal_score(average: float, cut: float) -> int:
    """What the average becomes with a typical error `cut` (0..1) smaller."""
    km = -math.log(min(max(average, 1), 4999) / 5000) / 0.000673
    return dist_to_score(km * (1 - cut))


@dataclass
class Clue:
    ratings: dict  # the clue's frequency, ease and reliability
    parts: list  # [(name, Stain or None when knowing it does not help)]
    size: int = 0  # how many of them can be taught: any beyond are finer areas already known

    def __post_init__(self) -> None:
        self.size = self.size or len(self.parts)

    def ease(self, known: int) -> float:
        """Ease of knowing only `known` parts: one point easier each time there are half as many."""
        whole = self.ratings.get("ease") or 5
        return min(10, whole + math.log2(self.size / max(known, 1)))

    def frequency(self) -> float:
        return (self.ratings.get("frequency") or 5) / 10

    def stains(self, known) -> list:
        """[(stain, chance)] of someone who knows these parts (indexes) of the clue."""
        stains = [self.parts[i][1] for i in known]
        return [(stain, self.frequency()) for stain in stains if stain and stain.useful]


def hedge(samples, mass) -> tuple:
    """The (lon, lat) with the best expected score on these samples."""
    return cached_hedge(np.column_stack((samples[:, :2], mass)), WORLD_SCALE_KM, TOLERANCE)[0]


@dataclass(eq=False)
class Stain:
    """Where one clue part is seen. Its hedge point is only searched for when something asks."""

    coverage: "Coverage"
    rows: np.ndarray  # the samples inside it
    share: np.ndarray  # how much of each one it covers (its shade)
    areas: list  # its geometries
    twin: "Stain | None" = None  # an earlier stain over the same area, whose point this one uses

    @cached_property
    def mass(self):
        return self.coverage.samples[self.rows, 2] * self.share

    @cached_property
    def point(self) -> tuple:
        if self.twin:
            return self.twin.point
        return hedge(self.coverage.samples[self.rows], self.mass)

    @cached_property
    def score(self):  # what its hedge point scores on each sample
        return _scores(self.point, self.coverage.vectors[self.rows])

    @cached_property
    def precision(self) -> float:
        return float(np.average(self.score, weights=self.mass))

    @property
    def useful(self) -> bool:  # beats guessing without it
        return self.precision > np.average(self.coverage.base[self.rows], weights=self.mass)

    @cached_property
    def geometry(self):
        return shapely.union_all([shapely.make_valid(g) for g in self.areas])

    def same_area(self, other: "Stain") -> bool:
        total, others = self.mass.sum(), other.mass.sum()
        if min(total, others) < SAME_AREA * max(total, others):
            return False
        _, i, j = np.intersect1d(self.rows, other.rows, assume_unique=True, return_indices=True)
        return np.minimum(self.mass[i], other.mass[j]).sum() >= SAME_AREA * max(total, others)


def thin(data, urban):
    """The coverage rows of country_samples, merged into grid cells until there are few enough.

    Urban and rural rows are never merged. Returns (lon, lat, weight) rows and whether each one is urban.
    """
    step = 0.02
    while True:
        x, y = (np.floor(data[:, i] / step).astype(np.int64) for i in (4, 5))
        cells, labels = np.unique(((x * 1_000_000 + y) << 1) | urban, return_inverse=True)
        if len(cells) <= MAX_SAMPLES:
            break
        step *= 1.4
    labels = labels.ravel()
    weights = np.bincount(labels, weights=data[:, 2])
    lon, lat = (np.bincount(labels, weights=data[:, 2] * data[:, i]) / weights for i in (4, 5))
    return np.column_stack((lon, lat, weights)), (cells & 1).astype(bool)


def _scores(point, vectors):
    distance = EARTH_KM * np.arccos(np.clip(vectors @ unit_vectors(*point), -1, 1))
    return 5000 * np.exp(-distance / WORLD_SCALE_KM)


class Coverage:
    def __init__(self, data, urban_areas=None) -> None:
        self.located = urban_areas is not None
        urban = np.zeros(len(data), dtype=bool)
        if self.located:
            urban = np.array(area_types(data[:, 5], data[:, 4], urban_areas)) == "urban"
        self.samples, self.urban = thin(data, urban)
        self.vectors = unit_vectors(self.samples[:, 0], self.samples[:, 1])
        self.weights = self.samples[:, 2] / self.samples[:, 2].sum()
        self.default = hedge(self.samples, self.samples[:, 2])
        self.base = _scores(self.default, self.vectors)
        self.focus = self.weights  # the weights lessons are ordered by
        self._pairs = {}
        self._areas = []  # one stain per different area

    def rate(self, stain: Stain, chance: float) -> float:
        """Share of the country's rounds in which the stain is seen."""
        return float(self.weights[stain.rows] @ stain.share) * chance

    def set_focus(self, urban: dict, states, regions: dict) -> None:
        """Count more where the player loses more: by area type and by region (`states`: one per sample)."""
        factor = np.ones(len(self.samples))
        if self.located:
            factor *= np.where(self.urban, urban.get("urban", 1.0), urban.get("rural", 1.0))
        if states is not None:
            factor *= np.array([regions.get(state, 1.0) for state in states])
        focus = self.weights * factor
        self.focus = focus / focus.sum()

    def share(self, location: str | None) -> float:
        """Share of the country's rounds where a clue of this location can be seen."""
        if not self.located or location not in {"Urban", "Rural"}:
            return 1.0
        return float(self.weights[self.urban == (location == "Urban")].sum())

    def parts(self, clue_stains, location: str | None = None) -> list:
        """[(name, Stain or None)] from the (name, areas) of hedge_map._stains."""
        result = []
        for name, areas in clue_stains:
            result.append((name, None))
            inside = np.zeros(len(self.samples))
            for geometry, share in areas:
                shape = in_range(shapely.make_valid(geometry))
                shapely.prepare(shape)
                inside[shapely.intersects_xy(shape, self.samples[:, 0], self.samples[:, 1])] = share
            if self.located and location in {"Urban", "Rural"}:  # such a clue is not seen elsewhere
                inside[self.urban != (location == "Urban")] = 0
            rows = np.flatnonzero(inside)
            if len(rows):
                stain = Stain(self, rows, inside[rows], [g for g, _ in areas])
                stain.twin = next((other for other in self._areas if stain.same_area(other)), None)
                if not stain.twin:
                    self._areas.append(stain)
                result[-1] = (name, stain)
        return result

    def pair(self, a: Stain, b: Stain) -> tuple:
        """(rows, score, hedge point or None) of seeing both; `a` is the more precise one."""
        if (a, b) not in self._pairs:
            rows, i, j = np.intersect1d(a.rows, b.rows, assume_unique=True, return_indices=True)
            score, point = a.score[i], None
            # the same area, or one wholly inside the other, has no third point to offer
            nested = len(rows) == min(len(a.rows), len(b.rows)) and (a.share == 1).all() and (b.share == 1).all()
            if len(rows) and (a.twin or a) is not (b.twin or b) and not nested:
                mass = self.samples[rows, 2] * a.share[i] * b.share[j]
                spot = hedge(self.samples[rows], mass)
                both = _scores(spot, self.vectors[rows])
                alone = max(np.average(score, weights=mass), np.average(b.score[j], weights=mass))
                if np.average(both, weights=mass) > alone + PAIR_GAIN:
                    score, point = both, spot
            self._pairs[a, b] = rows, score, point
        return self._pairs[a, b]

    def exact(self, stains: list) -> float:
        """Expected score of someone who knows these [(stain, chance)]; two seen together use their overlap's point."""
        stains = sorted(stains, key=lambda s: -s[0].precision)
        total = np.zeros(len(self.samples))
        unseen = np.ones(len(self.samples))
        only = []  # per earlier stain: the chance that it is the only one seen so far
        for stain, chance in stains:
            seen = np.zeros(len(self.samples))
            seen[stain.rows] = stain.share * chance
            for earlier, alone in only:
                rows, score, _ = self.pair(earlier, stain)
                if not len(rows):  # they never meet
                    continue
                total[rows] += alone[rows] * seen[rows] * score
                alone[rows] *= 1 - seen[rows]
            only.append((stain, unseen * seen))
            unseen *= 1 - seen
        for stain, alone in only:
            total[stain.rows] += alone[stain.rows] * stain.score
        return float(self.weights @ (total + unseen * self.base))


def plan(coverage: Coverage, clues: dict, national: dict, known: dict, average: float, goal: float, habits: dict) -> list:
    """[(clue id, part index or None if national, points it adds, rate)]: the next lessons until the goal.

    `national` is {clue id: (Clue, share of the country's rounds where it can be seen, countries it is also
    found in)}; they get back the points lost by guessing a country they rule out, regional ones the rest.

    The model starts from someone who knows only `known` ({clue id: part indexes}), who scores far less
    than the user. So its gains are shrunk to the share of the points the user is still missing.
    """
    have = {clue_id: set(known.get(clue_id, ())) for clue_id in clues}
    left = {}  # lesson -> share of rounds it would help in, weighted by where the user struggles
    for clue_id, clue in clues.items():
        for part, (_, stain) in enumerate(clue.parts):
            if stain and part not in have[clue_id]:
                left[clue_id, part] = float(coverage.focus[stain.rows] @ stain.share) * clue.frequency()
    confusions = habits["confusions"]  # {guessed country: share of the trips abroad}
    ruled_out = {}
    for clue_id, (clue, share, also_in) in national.items():
        ruled_out[clue_id] = [name for name in confusions if name not in also_in]
        if ruled_out[clue_id]:
            solved = sum(confusions[name] for name in ruled_out[clue_id])
            left[clue_id, None] = share * clue.frequency() * habits["abroad"] * solved

    def stains():
        return [s for clue_id, clue in clues.items() for s in clue.stains(have[clue_id])]

    def priority(lesson):
        clue_id, part = lesson
        ease = national[clue_id][0].ease(1) if part is None else clues[clue_id].ease(len(have[clue_id]) + 1)
        return left[lesson] * ease ** (1 + habits["miss"])

    abroad = habits["abroad"] * habits["abroad_gain"]
    reached = average + habits["pin"]
    current = coverage.exact(stains())
    scale = max(5000 - reached - abroad, 0) / max(5000 - current, 1)
    unseen = dict.fromkeys(confusions, 1.0)  # chance of seeing none of the new clues that rule each one out
    steps = []
    while left and reached < goal and len(steps) < MAX_STEPS:
        clue_id, part = lesson = max(left, key=priority)
        del left[lesson]
        if part is None:
            clue, share, _ = national[clue_id]
            seen, names = share * clue.frequency(), ruled_out[clue_id]
            gain = abroad * seen * sum(confusions[name] * unseen[name] for name in names)
            rate = seen * habits["abroad"] * sum(confusions[name] for name in names)
            if gain < MIN_GAIN:
                continue
            for name in names:
                unseen[name] *= 1 - seen
        else:
            stain = clues[clue_id].parts[part][1]
            have[clue_id].add(part)
            total = coverage.exact(stains())
            gain = (total - current) * scale
            if gain < MIN_GAIN:
                have[clue_id].remove(part)
                continue
            current, rate = total, coverage.rate(stain, clues[clue_id].frequency())
        reached += gain
        steps.append((clue_id, part, gain, rate))
    return steps


def hedge_map(coverage: Coverage, outline, entries: list, default_label: str) -> dict:
    """What to guess: entries are (label, known, Stain, chance); their overlaps get their own points."""
    entries = sorted(entries, key=lambda e: -e[2].precision)
    areas = {}  # clues over the same area are one entry
    for label, known, stain, _ in entries:
        labels, knows, _ = areas.setdefault(stain.twin or stain, ([], [], stain))
        labels.append(label)
        knows.append(known)
    spots = [(" / ".join(dict.fromkeys(n)), all(k), stain.point, stain.geometry) for n, k, stain in areas.values()]
    for i, (label_a, known_a, a, _) in enumerate(entries):
        for label_b, known_b, b, _ in entries[i + 1 :]:
            point = coverage.pair(a, b)[2]
            if point is not None:
                area = shapely.intersection(a.geometry, b.geometry)
                spots.append((f"{label_a} + {label_b}", known_a and known_b, point, area))
    spots.append((default_label, False, coverage.default, None))

    def feature(geometry, tag, color):
        return {"type": "Feature", "geometry": shapely.geometry.mapping(geometry), "properties": {"tag": tag, "color": color}}

    hedges, areas, points = [], [], []
    for n, (label, known, point, area) in enumerate(spots, 1):
        tag = f"{n}. {label}"
        color = "#9aa5b1" if area is None else f"hsl({round(n * 137.5) % 360}, 65%, 55%)"
        lon, lat = float(point[0]), float(point[1])
        hedges.append({"tag": tag, "color": color, "known": known, "lat": lat, "lon": lon})
        points.append(feature(shapely.Point(lon, lat), tag, color))
        if area is not None and not area.is_empty:
            areas.append(feature(shapely.simplify(area, 0.02), tag, color))
    border = feature(shapely.simplify(outline, 0.05).boundary, "", "#7a8794")
    return {"hedges": hedges, "outline": border, "areas": areas, "points": points}
