"""coach.py — Which regional clues of a country to learn next, and what each one adds.

The model: a learned clue is seen with a chance that depends on its ratings. The player uses the most
precise stain he sees (its hedge point), and the country's hedge point when he sees none.
A lesson is one part of a clue: a map-only clue has one per named area, any other clue has just one.
"""

import math
from dataclasses import dataclass

import numpy as np
import shapely

from src.analysis.scoring import dist_to_score
from src.geo.hedges import EARTH_KM, WORLD_SCALE_KM, cached_hedge, in_range, unit_vectors

MAX_SAMPLES = 20_000
MAX_STEPS = 20
MIN_GAIN = 1  # points
CLOSER = 0.9  # the goal: the typical error, 10% smaller


def goal_score(average: float) -> int:
    km = -math.log(min(max(average, 1), 4999) / 5000) / 0.000673
    return dist_to_score(km * CLOSER)


@dataclass
class Clue:
    ratings: dict  # the clue's frequency, ease and reliability
    parts: list  # [(name, stain or None when knowing it does not help)]

    def ease(self, known: int) -> float:
        """Ease of knowing only `known` parts: one point easier each time there are half as many."""
        whole = self.ratings.get("ease") or 5
        return min(10, whole + math.log2(len(self.parts) / max(known, 1)))

    def chance(self, known: int) -> float:
        """How often a learned part helps inside its area: it is there, you spot it and it is right."""
        there, right = ((self.ratings.get(key) or 5) / 10 for key in ("frequency", "reliability"))
        return there * self.ease(known) / 10 * right

    def stains(self, known: set) -> list:
        """[(stain, chance)] of someone who knows these parts (indexes) of the clue."""
        rating = self.chance(len(known))
        return [(self.parts[i][1], rating) for i in known if self.parts[i][1]]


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
        self.base = _scores(cached_hedge(self.samples, WORLD_SCALE_KM, 2)[0], self.vectors)

    def parts(self, clue_stains) -> list:
        """[(name, (precision, rows, share, score) or None)] from the (name, areas) of hedge_map._stains."""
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
                result[-1] = (name, (precision, rows, inside[rows], score))
        return result

    def average(self, stains: list) -> float:
        """Expected score of someone who knows these [(stain, chance)]."""
        total = np.zeros(len(self.samples))
        unseen = np.ones(len(self.samples))
        for (_, rows, share, score), rating in sorted(stains, key=lambda s: -s[0][0]):
            seen = share * rating
            total[rows] += unseen[rows] * seen * score
            unseen[rows] *= 1 - seen
        return float(self.weights @ (total + unseen * self.base))


def plan(coverage: Coverage, clues: dict, known: dict, average: float, goal: float) -> list[tuple]:
    """[(clue id, part index, points it adds)]: the best lesson each time, until the goal is reached.

    The model starts from someone who knows only `known` ({clue id: part indexes}), who scores far less
    than the user. So its gains are shrunk to the share of the points the user is still missing.
    """
    have = {clue_id: set(known.get(clue_id, ())) for clue_id in clues}

    def stains_without(skip):
        return [s for clue_id, clue in clues.items() if clue_id != skip for s in clue.stains(have[clue_id])]

    current = coverage.average(stains_without(None))
    scale = (5000 - average) / max(5000 - current, 1)
    steps, reached = [], average
    while reached < goal and len(steps) < MAX_STEPS:
        best = None
        for clue_id, clue in clues.items():
            others = None
            for part, (_, stain) in enumerate(clue.parts):
                if not stain or part in have[clue_id]:
                    continue
                if others is None:
                    others = stains_without(clue_id)
                chosen = have[clue_id] | {part}
                total = coverage.average(others + clue.stains(chosen))
                gain = total - current
                # Easy lessons first: two easy ones beat a single hard one
                worth = gain * clue.ease(len(chosen)) / 10
                if gain >= MIN_GAIN and (best is None or worth > best[0]):
                    best = (worth, clue_id, part, gain, total)
        if best is None:
            break
        _, clue_id, part, gain, current = best
        have[clue_id].add(part)
        reached += gain * scale
        steps.append((clue_id, part, gain * scale))
    return steps
