"""resources.py — Per-country links (maps, videos, documents), kept in data/resources/<CC>.json."""

import json
import re
import threading
import uuid
from pathlib import Path
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from src.i18n.errors import LocalizedHTTPException
from src.shared.paths import DATA_DIR

RESOURCES_DIR = DATA_DIR / "resources"

router = APIRouter()
_LOCK = threading.Lock()


class Resource(BaseModel):
    title: str
    url: str
    category: Literal["map", "video", "document"]


def _path(cc: str) -> Path:
    if not re.fullmatch(r"[A-Za-z]{2}", cc):
        raise LocalizedHTTPException(422, "invalid_country")
    return RESOURCES_DIR / f"{cc.upper()}.json"


def _load(path: Path) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []


def _save(path: Path, items: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _clean(body: Resource) -> dict:
    title, url = body.title.strip(), body.url.strip()
    # Only web links: anything else (javascript:, file:) must never end up in an href.
    if not title or not re.match(r"https?://\S+$", url, re.IGNORECASE):
        raise LocalizedHTTPException(422, "invalid_resource")
    return {"title": title, "url": url, "category": body.category}


def _index(items: list[dict], rid: str) -> int:
    for i, item in enumerate(items):
        if item["id"] == rid:
            return i
    raise LocalizedHTTPException(404, "resource_not_found")


@router.get("/countries/{cc}/resources")
def list_resources(cc: str):
    return {"items": _load(_path(cc))}


@router.post("/countries/{cc}/resources")
def add_resource(cc: str, body: Resource):
    path, new = _path(cc), _clean(body)
    with _LOCK:
        items = [*_load(path), {"id": uuid.uuid4().hex, **new}]
        _save(path, items)
    return {"items": items}


@router.put("/countries/{cc}/resources/{rid}")
def edit_resource(cc: str, rid: str, body: Resource):
    path, new = _path(cc), _clean(body)
    with _LOCK:
        items = _load(path)
        items[_index(items, rid)] = {"id": rid, **new}
        _save(path, items)
    return {"items": items}


@router.delete("/countries/{cc}/resources/{rid}")
def delete_resource(cc: str, rid: str):
    path = _path(cc)
    with _LOCK:
        items = _load(path)
        del items[_index(items, rid)]
        _save(path, items)
    return {"items": items}
