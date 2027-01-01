"""replay_facts.py — what happened in a round, worked out once: every report line is written from it.

It is also the one source of place names. The map data can spell a region differently from the
round's own record ("Northern Territory" / "Northern"), so the round's spelling always wins.
"""

import unicodedata
from dataclasses import dataclass

from src.analysis.replay_behavior import PIN_MERGE_MS, km_between
from src.analysis.replay_stages import is_5k
from src.analysis.scoring import dist_to_score

REGION_SCORE = 4000  # where the map data has no regions, this close counts as the right one


def plain(name: str) -> str:
    """A name for comparing: no case, no accents."""
    decomposed = unicodedata.normalize("NFKD", (name or "").casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


@dataclass(frozen=True)
class Pin:
    t: float
    km: float  # from the real spot
    spot: list  # [lat, lng]


@dataclass(frozen=True)
class RoundFacts:
    events: list
    real: dict
    guess: dict | None  # the round's record of the guess: lat, lng, cc, country, state
    score: int
    final_km: float | None  # of the guess
    locate: object  # (lat, lng) -> {country_code, country, state, ...} or None, from the map data

    def _same_region(self, admin: dict, lat: float, lng: float, name: str) -> dict:
        """`admin` spelled as the round spells it, if it is the region at (lat, lng)."""
        known = self.locate(lat, lng) or {}
        if (
            name
            and admin.get("state")
            and known.get("state") == admin.get("state")
            and known.get("country_code") == admin.get("country_code")
        ):
            return {**admin, "state": name}
        return admin

    def where(self, lat: float, lng: float) -> dict | None:
        admin = self.locate(lat, lng)
        if not admin:
            return None
        admin = self._same_region(admin, self.real["lat"], self.real["lng"], self.real["state"])
        if self.guess and admin.get("state") != self.real["state"]:
            admin = self._same_region(admin, self.guess["lat"], self.guess["lng"], self.guess["state"])
        return admin

    def pin_where(self, spot: list) -> dict:
        """Where a pin is. The guess is where the round says it is, even where the map data can't."""
        g = self.guess
        if g and g["cc"] and km_between(spot[0], spot[1], g["lat"], g["lng"]) <= 0.01:
            found = self.where(*spot) or {}
            state = g["state"] or (found.get("state", "") if found.get("country_code") == g["cc"] else "")
            return {"country_code": g["cc"], "country": g["country"], "state": state}
        return self.where(*spot) or {}

    def is_real_region(self, name: str) -> bool:
        return bool(name) and plain(name) == plain(self.real["state"])

    def in_real_region(self, lat: float, lng: float) -> bool:
        """The real country and, in it, the real region (by distance where there are no regions)."""
        at = self.pin_where([lat, lng])
        if at.get("country_code") != self.real["country_code"]:
            return False
        if self.real["state"] and at.get("state"):
            return self.is_real_region(at["state"])
        km = km_between(lat, lng, self.real["lat"], self.real["lng"])
        return dist_to_score(km) >= REGION_SCORE

    @property
    def start(self) -> float:
        return self.events[0]["time"]

    @property
    def end(self) -> float:
        return self.events[-1]["time"]

    @property
    def pins(self) -> list[Pin]:
        out = []
        for e in self.events:
            if e["type"] == "PinPosition":
                lat, lng = e["payload"]["lat"], e["payload"]["lng"]
                km = km_between(lat, lng, self.real["lat"], self.real["lng"])
                if out and e["time"] - out[-1].t <= PIN_MERGE_MS:
                    out.pop()  # moved right away: the grades count these as one pin
                out.append(Pin(e["time"], km, [lat, lng]))
        return out

    @property
    def best_score(self) -> int:
        """What the round would have scored, had its best pin been the one sent."""
        pins = self.pins
        if not pins or self.final_km is None:
            return self.score
        best = min(pins, key=lambda p: p.km)
        gain = dist_to_score(best.km) - dist_to_score(self.final_km)
        if gain <= 0:
            return self.score
        return 5000 if is_5k(best.km) else min(5000, self.score + gain)
