"""coach.py — Which regional clues of a country to learn next, and what each one adds.

The model: a learned clue is seen with a chance that depends on its ratings. The player uses the most
precise stain he sees (its hedge point), and the country's hedge point when he sees none.
"""

import math

import numpy as np
import shapely

from src.analysis.scoring import dist_to_score
from src.geo.hedges import EARTH_KM, WORLD_SCALE_KM, cached_hedge, in_range, unit_vectors

MAX_SAMPLES = 20_000
MAX_STEPS = 15
MIN_GAIN = 1  # points
CLOSER = 0.9  # the goal: the typical error, 10% smaller


def goal_score(average: float) -> int:
    km = -math.log(min(max(average, 1), 4999) / 5000) / 0.000673
    return dist_to_score(km * CLOSER)


def chance(clue: dict) -> float:
    """How often a learned clue helps inside its area: it is there, you spot it and it is right."""
    return math.prod((clue.get(key) or 5) / 10 for key in ("frequency", "ease", "reliability"))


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

    def stains(self, clue_stains, rating: float) -> list:
        """[(precision, rows, chance, score)] of one clue, from the (name, areas) of hedge_map._stains."""
        result = []
        for _, areas in clue_stains:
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
                result.append((precision, rows, inside[rows] * rating, score))
        return result

    def average(self, stains: list) -> float:
        """Expected score of someone who knows these stains."""
        total = np.zeros(len(self.samples))
        unseen = np.ones(len(self.samples))
        for _, rows, seen, score in sorted(stains, key=lambda s: -s[0]):
            total[rows] += unseen[rows] * seen * score
            unseen[rows] *= 1 - seen
        return float(self.weights @ (total + unseen * self.base))


def plan(coverage: Coverage, stains: dict, known: set, needed: float) -> list[tuple]:
    """[(clue id, points it adds)]: the best clue each time, until `needed` points are added."""
    have = [s for clue_id in known for s in stains.get(clue_id, [])]
    left = {clue_id: s for clue_id, s in stains.items() if clue_id not in known and s}
    current = coverage.average(have)
    steps, gained = [], 0.0
    while left and gained < needed and len(steps) < MAX_STEPS:
        results = {clue_id: coverage.average(have + s) for clue_id, s in left.items()}
        best = max(results, key=results.get)
        gain = results[best] - current
        if gain < MIN_GAIN:
            break
        have += left.pop(best)
        current = results[best]
        gained += gain
        steps.append((best, gain))
    return steps
