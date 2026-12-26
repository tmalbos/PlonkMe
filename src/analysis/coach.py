"""coach.py — Which regional clues of a country to learn next, and what each one adds.

The model: inside its area, a learned clue is seen as often as its frequency says (times the shade of
the stain). Seeing one, the player guesses its hedge point; seeing several, the hedge point of where
they overlap; seeing none, the country's. A lesson is one part of a clue: a map-only clue has one per
named area, any other clue has just one.

The goal has to show up soon, not only in the long run, so a lesson counts towards it as much as it is
likely to be seen in the next few rounds. Rare ones count for less, and so more lessons are needed.
"""

import math
from dataclasses import dataclass

import numpy as np
import shapely
import shapely.geometry

from src.analysis.scoring import dist_to_score
from src.geo.hedges import EARTH_KM, WORLD_SCALE_KM, cached_hedge, in_range, unit_vectors

MAX_SAMPLES = 20_000
MAX_STEPS = 40
MIN_GAIN = 1  # points
SOON_ROUNDS = 5  # rounds of the country in which the goal should show up
TRIED_PARTS = 5  # of each clue, per step: the most promising ones
PAIR_GAIN = 50  # points an overlap needs over its best clue to be worth its own hedge point
CLOSER = 0.9  # the goal: the typical error, 10% smaller


def goal_score(average: float) -> int:
    km = -math.log(min(max(average, 1), 4999) / 5000) / 0.000673
    return dist_to_score(km * CLOSER)


@dataclass
class Clue:
    ratings: dict  # the clue's frequency, ease and reliability
    parts: list  # [(name, Stain or None when knowing it does not help)]

    def ease(self, known: int) -> float:
        """Ease of knowing only `known` parts: one point easier each time there are half as many."""
        whole = self.ratings.get("ease") or 5
        return min(10, whole + math.log2(len(self.parts) / max(known, 1)))

    def frequency(self) -> float:
        return (self.ratings.get("frequency") or 5) / 10

    def stains(self, known) -> list:
        """[(stain, chance)] of someone who knows these parts (indexes) of the clue."""
        return [(self.parts[i][1], self.frequency()) for i in known if self.parts[i][1]]


@dataclass(eq=False)
class Stain:
    precision: float  # mean score of its hedge point inside it
    rows: np.ndarray  # the samples inside it
    share: np.ndarray  # how much of each one it covers (its shade)
    score: np.ndarray  # what its hedge point scores on each one
    point: tuple  # (lon, lat)
    geometry: object


def thin(data):
    """The coverage rows of country_samples, merged into grid cells until there are few enough."""
    step = 0.02
    while True:
        cells, labels = np.unique(np.floor(data[:, 4:6] / step), axis=0, return_inverse=True)
        if len(cells) <= MAX_SAMPLES:
            break
        step *= 1.4
    labels = labels.ravel()
    weights = np.bincount(labels, weights=data[:, 2])
    lon, lat = (np.bincount(labels, weights=data[:, 2] * data[:, i]) / weights for i in (4, 5))
    return np.column_stack((lon, lat, weights))


def _scores(point, vectors):
    distance = EARTH_KM * np.arccos(np.clip(vectors @ unit_vectors(*point), -1, 1))
    return 5000 * np.exp(-distance / WORLD_SCALE_KM)


class Coverage:
    def __init__(self, data) -> None:
        self.samples = thin(data)
        self.vectors = unit_vectors(self.samples[:, 0], self.samples[:, 1])
        self.weights = self.samples[:, 2] / self.samples[:, 2].sum()
        self.default = cached_hedge(self.samples, WORLD_SCALE_KM, 2)[0]
        self.base = _scores(self.default, self.vectors)
        self._pairs = {}

    def rate(self, stain: Stain, chance: float) -> float:
        """Share of the country's rounds in which the stain is seen."""
        return float(self.weights[stain.rows] @ stain.share) * chance

    def parts(self, clue_stains) -> list:
        """[(name, Stain or None)] from the (name, areas) of hedge_map._stains."""
        result = []
        for name, areas in clue_stains:
            result.append((name, None))
            inside = np.zeros(len(self.samples))
            for geometry, share in areas:
                shape = in_range(shapely.make_valid(geometry))
                shapely.prepare(shape)
                inside[shapely.intersects_xy(shape, self.samples[:, 0], self.samples[:, 1])] = share
            rows = np.flatnonzero(inside)
            if not len(rows):
                continue
            mass = self.samples[rows, 2] * inside[rows]
            point = cached_hedge(np.column_stack((self.samples[rows, :2], mass)), WORLD_SCALE_KM, 2)[0]
            score = _scores(point, self.vectors[rows])
            if np.average(score, weights=mass) > np.average(self.base[rows], weights=mass):
                precision = float(np.average(score, weights=mass))
                geometry = shapely.union_all([shapely.make_valid(g) for g, _ in areas])
                result[-1] = (name, Stain(precision, rows, inside[rows], score, point, geometry))
        return result

    def average(self, stains: list) -> float:
        """Expected score of someone who knows these [(stain, chance)]."""
        total = np.zeros(len(self.samples))
        unseen = np.ones(len(self.samples))
        for stain, chance in sorted(stains, key=lambda s: -s[0].precision):
            rows, seen = stain.rows, stain.share * chance
            total[rows] += unseen[rows] * seen * stain.score
            unseen[rows] *= 1 - seen
        return float(self.weights @ (total + unseen * self.base))

    def pair(self, a: Stain, b: Stain) -> tuple:
        """(rows, score, hedge point or None) of seeing both; `a` is the more precise one."""
        if (a, b) not in self._pairs:
            rows, i, j = np.intersect1d(a.rows, b.rows, assume_unique=True, return_indices=True)
            score, point = a.score[i], None
            mass = self.samples[rows, 2] * a.share[i] * b.share[j]
            if len(rows):
                hedge = cached_hedge(np.column_stack((self.samples[rows, :2], mass)), WORLD_SCALE_KM, 2)[0]
                both = _scores(hedge, self.vectors[rows])
                alone = max(np.average(score, weights=mass), np.average(b.score[j], weights=mass))
                if np.average(both, weights=mass) > alone + PAIR_GAIN:
                    score, point = both, hedge
            self._pairs[a, b] = rows, score, point
        return self._pairs[a, b]

    def exact(self, stains: list) -> float:
        """Like `average`, but two clues seen together use the hedge point of their overlap."""
        stains = sorted(stains, key=lambda s: -s[0].precision)
        total = np.zeros(len(self.samples))
        unseen = np.ones(len(self.samples))
        only = []  # per earlier stain: the chance that it is the only one seen so far
        for stain, chance in stains:
            seen = np.zeros(len(self.samples))
            seen[stain.rows] = stain.share * chance
            for earlier, alone in only:
                rows, score, _ = self.pair(earlier, stain)
                total[rows] += alone[rows] * seen[rows] * score
                alone[rows] *= 1 - seen[rows]
            only.append((stain, unseen * seen))
            unseen *= 1 - seen
        for stain, alone in only:
            total[stain.rows] += alone[stain.rows] * stain.score
        return float(self.weights @ (total + unseen * self.base))


def _promising(coverage: Coverage, clue: Clue, have: set) -> list[tuple]:
    """[(part index, how often it comes up)] of the new parts of a clue worth trying."""
    frequency = clue.frequency()
    left = [
        (i, coverage.rate(stain, frequency), stain.precision)
        for i, (_, stain) in enumerate(clue.parts)
        if stain and i not in have
    ]
    left.sort(key=lambda p: -p[1] * p[2])
    return [(i, rate) for i, rate, _ in left[:TRIED_PARTS]]


def _soon(rate: float) -> float:
    """Chance of seeing it at least once in the next rounds."""
    return 1 - (1 - min(rate, 1)) ** SOON_ROUNDS


def plan(coverage: Coverage, clues: dict, known: dict, average: float, goal: float) -> list[tuple]:
    """[(clue id, part index, points it adds soon, rate)]: the best lesson each time, until the goal is reached.

    The model starts from someone who knows only `known` ({clue id: part indexes}), who scores far less
    than the user. So its gains are shrunk to the share of the points the user is still missing.
    Lessons are picked ignoring overlaps (much faster), and then counted with them.
    """
    have = {clue_id: set(known.get(clue_id, ())) for clue_id in clues}

    def stains_without(skip=None):
        return [s for clue_id, clue in clues.items() if clue_id != skip for s in clue.stains(have[clue_id])]

    current = coverage.exact(stains_without())
    scale = (5000 - average) / max(5000 - current, 1)
    steps, reached = [], average
    while reached < goal and len(steps) < MAX_STEPS:
        best, single = None, coverage.average(stains_without())
        for clue_id, clue in clues.items():
            others = None
            for part, rate in _promising(coverage, clue, have[clue_id]):
                if others is None:
                    others = stains_without(clue_id)
                chosen = have[clue_id] | {part}
                gain = coverage.average(others + clue.stains(chosen)) - single
                # What shows up soon, easy lessons first: two easy ones beat a single hard one
                worth = gain * _soon(rate) * clue.ease(len(chosen)) / 10
                if gain >= MIN_GAIN and (best is None or worth > best[0]):
                    best = (worth, clue_id, part, rate)
        if best is None:
            break
        _, clue_id, part, rate = best
        have[clue_id].add(part)
        total = coverage.exact(stains_without())
        gain, current = (total - current) * scale * _soon(rate), total
        reached += gain
        steps.append((clue_id, part, gain, rate))
    return steps


def hedge_map(coverage: Coverage, outline, entries: list, default_label: str) -> dict:
    """What to guess: entries are (label, known, Stain, chance); their overlaps get their own points."""
    entries = sorted(entries, key=lambda e: -e[2].precision)
    spots = [(label, known, stain.point, stain.geometry) for label, known, stain, _ in entries]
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
