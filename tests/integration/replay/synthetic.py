"""A made-up map and made-up rounds, run through the real report pipeline."""

import asyncio
from types import SimpleNamespace

from shapely.geometry import Point, box

from src.analysis.replay_behavior import km_between
from src.analysis.replay_narrative import render
from src.analysis.scoring import dist_to_score
from src.api.routers.replay_report import _round_payload
from src.i18n.lang import catalog

# Two neighbouring rectangular countries near the equator: {code: (name, {region: outline})}
_MAP = {
    "XA": ("Alphaland", {"Arden": box(0, 0, 4, 8), "Brisk": box(4, 0, 8, 8)}),
    "XB": ("Betaland", {"Corvo": box(8, 0, 16, 8)}),
}
_REAL = (4.0, 2.0)  # lat, lng: in Arden, Alphaland

# name -> (time limit in s, stored round time in s, actions). Each round is the shortest one found
# that sets off one known problem (or, for the last two, checks one fix).
ROUNDS: dict[str, tuple] = {
    "quick_5k": (None, None, [(49, "guess", 4.0, 2.0)]),
    "long_search_after_pin": (
        None,
        None,
        [
            (18, "open"),
            (26, "pin", 1, 1),
            (88, "guess", 1, 1),
        ],
    ),
    "walking_with_map_open": (
        None,
        None,
        [
            (10, "open"),
            (22, "walk", -1),
            (26, "walk", -1),
            (33, "walk", -1),
            (45, "guess", 4, 9),
        ],
    ),
    "found_region_then_pinned_abroad": (
        None,
        None,
        [
            (6, "open"),
            (7, "view", 4, 5.5, 5),
            (9, "view", 4, 3.8, 8),
            (10, "pin", 4, 9),
            (44, "guess", 4, 9),
        ],
    ),
    "moved_off_a_5k_pin": (None, None, [(46, "pin", 4.0002, 2.0), (49, "guess", 1, 1)]),
    "single_pin": (None, None, [(49, "pin", 4.05, 2.03), (58, "guess", 4.05, 2.03)]),
    "zoomed_into_the_real_region": (
        None,
        None,
        [
            (17, "open"),
            (18, "view", 4, 9, 3),
            (26, "view", 1, 1, 8),
            (62, "guess", 4, 9),
        ],
    ),
    "far_pin_then_closer": (
        None,
        None,
        [
            (12, "open"),
            (13, "view", 4, 3.8, 8),
            (29, "view", 5.5, 2.5, 9),
            (72, "pin", 7.5, 7.5),
            (97, "guess", 5.5, 2.5),
        ],
    ),
    # The stored time says the limit was reached, but the guess came long before it.
    "confirmed_early": (180, 180, [(63, "pin", 4.3, 2.2), (64, "guess", 4.3, 2.2)]),
    "timed_out": (180, 180, [(170, "pin", 4.3, 2.2), (178.5, "guess", 4.3, 2.2)]),
}


def _locate(lat: float, lng: float) -> dict | None:
    for code, (country, regions) in _MAP.items():
        for state, outline in regions.items():
            if outline.covers(Point(lng, lat)):
                return {
                    "country_code": code,
                    "country": country,
                    "state": state,
                    "subregion": "",
                    "city": "",
                }
    return None


def _countries_in(west: float, south: float, east: float, north: float) -> list:
    view = box(west, south, east, north)
    return [
        (code, outline)
        for code, (_, regions) in _MAP.items()
        for outline in regions.values()
        if outline.intersects(view)
    ]


def _region_bounds(code: str, state: str) -> tuple | None:
    outline = _MAP.get(code, ("", {}))[1].get(state)
    return outline.bounds if outline else None


def _events(actions: list[tuple]) -> list[dict]:
    """(seconds, kind, *args) -> the stored replay format."""
    lat0, lng0 = _REAL
    events = [{"time": 0, "type": "PanoPosition", "payload": {"lat": lat0, "lng": lng0}}]

    def add(t: float, type_: str, **payload) -> None:
        events.append({"time": round(t * 1000), "type": type_, "payload": payload})

    for t, kind, *args in actions:
        if kind in {"open", "close"}:
            add(t, "MapDisplay", isActive=kind == "open")
        elif kind == "view":  # the map moves there, at that zoom
            add(t, "MapPosition", lat=args[0], lng=args[1])
            add(t + 0.01, "MapZoom", zoom=args[2])
        elif kind == "walk":  # to the n-th position up the road
            add(t, "PanoPosition", lat=lat0 + args[0] * 0.0001, lng=lng0)
        else:
            type_ = {"pin": "PinPosition", "guess": "GuessWithLatLng"}[kind]
            add(t, type_, lat=args[0], lng=args[1])
    return events


def build(name: str) -> SimpleNamespace:
    limit_s, stored_s, actions = ROUNDS[name]
    events = _events(actions)
    lat, lng = next(e["payload"] for e in events if e["type"] == "GuessWithLatLng").values()
    admin = _locate(lat, lng) or {}
    distance = km_between(*_REAL, lat, lng)
    row = {
        "round_number": 1,
        "score": dist_to_score(distance),
        "distance_km": round(distance, 1),
        "steps": 0,
        "time_sec": stored_s or round(events[-1]["time"] / 1000),
        "time_limit_sec": limit_s,
        "events": events,
        "real_latitude": _REAL[0],
        "real_longitude": _REAL[1],
        "real_country_code": "XA",
        "real_country": "Alphaland",
        "real_state": "Arden",
        "real_subregion": "",
        "real_city": "",
        "real_area_type": "rural",
        "guess_latitude": lat,
        "guess_longitude": lng,
        "guess_country_code": admin.get("country_code", ""),
        "guess_country": admin.get("country", ""),
        "guess_state": admin.get("state", ""),
        "guess_city": "",
    }
    report = _round_payload(dict(row), _locate, _countries_in, _region_bounds)
    shown = render(report["timeline"], asyncio.run(catalog("replay")), "en")
    summary = [s["text"] for s in render(report["summary"], asyncio.run(catalog("replay")), "en")]
    lines = sorted(
        (
            SimpleNamespace(
                t=e["t_ms"],
                key=e["msg"][0],
                params=e["msg"][1],
                prefix=e.get("prefix"),
                text=line["text"],
            )
            for e, line in zip(report["timeline"], shown, strict=True)
        ),
        key=lambda line: line.t,
    )
    return SimpleNamespace(
        name=name, row=row, report=report, events=events, lines=lines, summary=summary
    )
