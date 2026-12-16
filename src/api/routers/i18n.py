"""i18n.py — Locale catalogs, one namespace per request so the frontend loads them lazily."""

import re

from fastapi import APIRouter

from src.i18n.errors import LocalizedHTTPException
from src.i18n.lang import catalog, current_lang

router = APIRouter()

_NAMESPACE_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")


@router.get("/i18n")
async def get_lang():
    """Active language, so the UI can pick the right catalogs at boot."""
    return {"lang": current_lang()}


@router.get("/i18n/{namespace}")
async def get_namespace(namespace: str):
    """Every message in one namespace for the active language."""
    if not _NAMESPACE_RE.match(namespace):
        raise LocalizedHTTPException(404, "unknown_namespace")
    return {"lang": current_lang(), "messages": await catalog(namespace)}
