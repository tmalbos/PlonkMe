"""plonkit.py — import a country's Plonkit guide clue by clue."""

import asyncio
import contextlib
import io
import json
import logging
import math
import re
import time
import unicodedata
import urllib.parse
from collections import OrderedDict
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

from fastapi import APIRouter, Request, Response
from fastapi.responses import StreamingResponse
from PIL import Image
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from src.api.deps import get_ctx
from src.explore.country_clues.clue_imports.clue_titles import (
    DEFAULT_LOCATION,
    category_for,
    classify_full,
)
from src.explore.country_clues.regional_stain_areas import _borders, _outline
from src.i18n.errors import LocalizedHTTPException

logger = logging.getLogger("uvicorn.error")
router = APIRouter()

BASE = "https://www.plonkit.net"
ISRAEL_WEST_BANK_SLUG = "israel-west-bank"
ISRAEL_WEST_BANK_SHARED = {
    "Lxx7", "UXde", "26il", "cY6B", "Xg52", "cn98", "OiB7", "aDf0", "LiS4", "8sED",
    "QlFr", "ik9R", "q6eN", "5SOq", "laqT", "McC9", "5uEB", "l6Gd", "bTSZ", "8SBk",
}
ISRAEL_WEST_BANK_COUNTRY_TIPS = {
    "IL": {
        "4Y89", "HUcN", "dPE9", "XZS5", "DjZZ", "cUXB", "8ktx", "6r1q", "vYUO",
        "LWEc", "8gNf", "nIuy", "qZaS", "SBtu", "D6Hi", "pTNG", "YgqZ", "gafP",
        "bhS4", "hFUY", "rMis", "x53j", "xiPx", "BogJ", "87Ha", "TTYJ", "5VTI",
        "o2lV", "wUDq", "B8PX", "algU", "OyOI", "ohFr", "WRHe", "fagW", "qG8X",
    },
    "PS": {"yoLh", "isW8", "jBWo", "z5QI", "vqbJ", "NQSw", "n3eR", "0SY5"},
}
SPACES_RE = re.compile(r"[ \t]+")
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
MAX_SESSIONS = 3
PAUSE_S = 3.0
MAX_WAIT_S = 60.0  # longer than this to wait after a 429: stop retrying and tell the user
MAPS_RE = re.compile(
    r"https?://(?:maps\.app\.goo\.gl|goo\.gl/maps|(?:www\.)?google\.[a-z.]+/maps)\S*", re.IGNORECASE
)
# A section whose title has this word holds spotlight clues.
SPOTLIGHT_RE = re.compile(r"\bspotlights?\b", re.IGNORECASE)
TITLE_KEYS = ("title", "name", "label", "heading", "header")

_SESSIONS: OrderedDict[str, dict] = OrderedDict()


def read_guide(html: str) -> dict:
    """Pull the embedded guide JSON out of a Plonkit page."""
    match = re.search(
        r'<script id="__PRELOADED_DATA__" type="application/json">(.*?)</script>',
        html,
        re.DOTALL,
    )
    if not match:
        msg = "This page has no __PRELOADED_DATA__ block (is it a Plonkit guide?)"
        raise ValueError(msg)
    payload = json.loads(match.group(1))
    guide = payload.get("data", {}).get("public")
    if not guide:
        msg = "The page did not contain a public guide"
        raise ValueError(msg)
    return guide


def national_step(guide: dict) -> dict:
    """Return the first step, which is Plonkit's national 'Identifying …' section."""
    steps = guide.get("steps") or []
    if not steps:
        msg = "This guide has no steps"
        raise ValueError(msg)
    first = steps[0]
    title = (first.get("title") or "").lower()
    if "identifying" not in title:
        msg = f"First step is {first.get('title')!r}, not an 'Identifying ...' section"
        raise ValueError(msg)
    return first


# A bold pair, matched from its opening ** so a closing one is never taken for the start of the next.
BOLD_RE = re.compile(r"\*\*((?:(?!\*\*)[^\n])+)\*\*")
# Links and URLs (kept as they are), or an _italic_ phrase.
ITALIC_RE = re.compile(
    r"(\]\([^)\s]*\)|https?://[^\s)]+)"
    r"|(?<![\w\\])_(?!_)([^_\n]+)(?:(?<=\s)_(?!_)|(?<!\s)_(?!\w))"
)


def _wrap(inner: str, mark: str) -> str:
    """`inner` between two `mark`s, with its outer spaces moved outside of them."""
    core = inner.strip()
    if not core:
        return inner
    before = " " if inner[0].isspace() else ""
    after = " " if inner[-1].isspace() else ""
    return f"{before}{mark}{core}{mark}{after}"


def clean_text(paragraphs: list[str]) -> str:
    """Join Plonkit's paragraphs with blank lines and repair its markdown quirks."""
    out: list[str] = []
    for raw in paragraphs:
        text = raw.strip().replace("\u00a0", " ")
        # Relative guide links (e.g. an infographic) stay usable in the clue card.
        text = re.sub(r"\]\((/(?!/)[^\s)]+)\)", rf"]({BASE}\1)", text)
        # Plonkit sometimes leaves a space inside the markers ("**Town signs **are").
        text = BOLD_RE.sub(lambda m: _wrap(m[1], "**"), text)
        # The app writes italics as *text*, Plonkit as _text_.
        text = ITALIC_RE.sub(lambda m: m[1] or _wrap(m[2], "*"), text)
        text = SPACES_RE.sub(" ", text).strip()
        if text:
            out.append(text)
    return "\n\n".join(out)


def _slug(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def guide_urls(cc: str, name: str) -> list[str]:
    if cc in ISRAEL_WEST_BANK_COUNTRY_TIPS:
        return [f"{BASE}/{ISRAEL_WEST_BANK_SLUG}"]
    slugs = dict.fromkeys([_slug(name), _slug(re.sub(r"^the ", "", name, flags=re.IGNORECASE))])
    return [f"{BASE}/{slug}" for slug in slugs]


def guide_matches_country(guide: dict, cc: str) -> bool:
    code = str(guide.get("code") or "").upper()
    return code == cc or (
        cc == "PS" and code == "IL" and guide.get("slug") == ISRAEL_WEST_BANK_SLUG
    )


def guide_steps(guide: dict, cc: str) -> list[dict]:
    steps = guide.get("steps") or []
    if guide.get("slug") != ISRAEL_WEST_BANK_SLUG or cc not in ISRAEL_WEST_BANK_COUNTRY_TIPS:
        return steps
    known_ids = ISRAEL_WEST_BANK_SHARED.union(*ISRAEL_WEST_BANK_COUNTRY_TIPS.values())
    unclassified = {
        str(item.get("id") or "(missing ID)")
        for step in steps
        for item in (step.get("items") or [])
        if item.get("kind") == "tip" and item.get("id") not in known_ids
    }
    if unclassified:
        msg = f"Unclassified tips in the Israel and West Bank guide: {', '.join(sorted(unclassified))}"
        raise ValueError(msg)
    ids = ISRAEL_WEST_BANK_SHARED | ISRAEL_WEST_BANK_COUNTRY_TIPS[cc]
    return [
        {
            **step,
            "items": [
                item
                for item in (step.get("items") or [])
                if item.get("kind") != "tip" or item.get("id") in ids
            ],
        }
        for step in steps
    ]


def _title_of(node: dict) -> str | None:
    """The readable title of a step or divider, or None when it carries none."""
    for key in TITLE_KEYS:
        v = node.get(key)
        if isinstance(v, str) and v.strip():
            return v.strip()
        if isinstance(v, list):
            text = " ".join(x.strip() for x in v if isinstance(x, str) and x.strip())
            if text:
                return text
    return None


def _section_title(step: dict, number: int) -> str:
    """The name of a guide step, or "Section N" when the step carries no readable title."""
    return _title_of(step) or f"Section {number}"


def _find_link(data: dict) -> str | None:
    """First Google Maps link in the tip, looking at its image first."""

    def walk(x):
        if isinstance(x, str):
            m = MAPS_RE.search(x)
            return m.group(0).rstrip(").,;") if m else None
        if isinstance(x, dict):
            for v in x.values():
                if r := walk(v):
                    return r
        if isinstance(x, list):
            for v in x:
                if r := walk(v):
                    return r
        return None

    return walk(data.get("image")) or walk(data)


def _find_links(data: dict) -> list[str]:
    """Every Google Maps link in the tip, the one on its image first, without repeats."""
    found: list[str] = []

    def walk(x) -> None:
        if isinstance(x, str):
            for m in MAPS_RE.finditer(x):
                link = m.group(0).rstrip(").,;*")
                if link not in found:
                    found.append(link)
        elif isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(data.get("image"))
    walk(data)
    return found


async def _resolve(client, url: str) -> str:
    """Follow a short maps link to the full URL (it carries the coordinates and view angle)."""
    if not re.search(r"goo\.gl", url):
        return url
    r = await client.get(url, headers={"User-Agent": UA}, follow_redirects=True, timeout=20)
    final = str(r.url)
    parts = urlparse(final)
    if "consent." in (parts.hostname or ""):
        cont = parse_qs(parts.query).get("continue")
        if cont:
            final = cont[0]
    return final


def _close(s: dict) -> None:
    for t in s["tasks"].values():
        t.cancel()
    s["tasks"].clear()
    if s.get("warm"):
        s["warm"].cancel()


def _log_blocked(where: str, r) -> None:
    """Log what Plonkit answered instead of 200: tells a rate limit apart from a Cloudflare challenge."""
    keep = (
        "retry-after",
        "cf-mitigated",
        "server",
        "cf-ray",
        "content-type",
        "x-ratelimit-remaining",
        "x-ratelimit-reset",
    )
    headers = {k: v for k, v in r.headers.items() if k.lower() in keep}
    logger.warning(
        "Plonkit import: %s answered %s, headers=%s, body=%r",
        where,
        r.status_code,
        headers,
        r.text[:300],
    )


async def _warm(ctx, cc: str) -> None:
    """Load the country outline / borders now so the stain tool is quick when a regional clue comes."""
    try:
        await ctx.geodata_ready.wait()
        local = ctx.local_geo
        if local is None:
            return
        await run_in_threadpool(_outline, local, cc)
        await run_in_threadpool(_borders, local, cc)
    except Exception:
        logger.exception("Plonkit import: could not warm geo layers")


async def _wait(s: dict, secs: float) -> None:
    """Sleep, and let the UI know how long the user has to wait."""
    s["wait_until"] = time.time() + secs
    await asyncio.sleep(secs)


def _image_size(data: bytes) -> tuple[int, int] | None:
    """(width, height) from the first bytes of an image, or None while there are too few."""
    try:
        with Image.open(io.BytesIO(data)) as im:
            return im.size
    except Exception:  # noqa: BLE001
        return None


async def _build(ctx, s: dict, i: int) -> dict:
    tip = s["tips"][i]
    meta = s["meta"][i]
    async with s["lock"]:  # one download at a time, with a pause: Plonkit must not see a burst
        try:
            client = ctx.http_client
            url = tip["image_url"]
            full = f"{BASE}{url}" if url.startswith("/") else url
            full = urllib.parse.quote(full, safe=":/?#[]@!$&'()*+,;=%~")
            delay = 10.0
            for _ in range(8):  # "too many requests": wait (as long as Plonkit asks) and try again
                gap = s["last"] + PAUSE_S - time.monotonic()
                if gap > 0:  # never two requests to Plonkit closer than PAUSE_S
                    await _wait(s, gap)
                async with client.stream(
                    "GET",
                    full,
                    headers={"User-Agent": UA, "Referer": s["page_url"]},
                    follow_redirects=True,
                    timeout=30,
                ) as r:
                    s["last"] = time.monotonic()
                    if r.status_code >= 400:
                        await r.aread()
                        _log_blocked(full, r)
                    if r.status_code != 429:
                        r.raise_for_status()
                        meta["media"] = r.headers.get("content-type", "image/png")
                        body = bytearray()
                        async for chunk in r.aiter_bytes():
                            body += chunk
                            if meta["size"] is None and (size := _image_size(bytes(body))):
                                meta["size"] = (
                                    size  # the UI can size its box before the rest arrives
                                )
                                meta["ev"].set()
                        return {"data": bytes(body), "media": meta["media"]}
                    asked = 0.0
                    with contextlib.suppress(ValueError):
                        asked = float(r.headers.get("Retry-After", 0))
                delay = max(delay, asked)
                if delay > MAX_WAIT_S:
                    mins = max(1, round(delay / 60))
                    return {
                        "error": f"Plonkit is limiting requests. Try again in about {mins} min."
                    }
                await _wait(s, delay)
                delay *= 2
            msg = "Plonkit kept answering 'too many requests'."
            raise RuntimeError(msg)  # noqa: TRY301
        except Exception as e:
            logger.exception("Plonkit import: clue %s failed", i)
            return {"error": f"Could not load clue {i + 1}: {e}"}
        finally:
            meta["ev"].set()


def _task(ctx, s: dict, i: int) -> asyncio.Task:
    t = s["tasks"].get(i)
    if t is None or t.cancelled():
        s["meta"][i] = {"size": None, "media": "image/png", "ev": asyncio.Event()}
        t = s["tasks"][i] = asyncio.create_task(_build(ctx, s, i))
    return t


class StartBody(BaseModel):
    cc: str


@router.post("/import/plonkit/start")
async def plonkit_start(body: StartBody, request: Request):
    ctx = get_ctx(request)
    if not re.fullmatch(r"[A-Za-z]{2}", body.cc):
        raise LocalizedHTTPException(422, "invalid_country")
    cc = body.cc.upper()
    await ctx.geoguessr_ready.wait()
    row = await ctx.db_adapter.fetch_one("SELECT name FROM country WHERE code = $1", cc)
    if not row:
        raise LocalizedHTTPException(404, "country_not_in_database")
    name = row["name"]
    guide, page_url = None, ""
    for page_url in guide_urls(cc, name):
        try:
            r = await ctx.http_client.get(
                page_url, headers={"User-Agent": UA}, follow_redirects=True, timeout=30
            )
            if r.status_code != 200:
                if r.status_code != 404:
                    _log_blocked(page_url, r)
                continue
            g = read_guide(r.text)
        except Exception:  # noqa: BLE001
            continue
        if guide_matches_country(g, cc):
            guide = g
            break
    if guide is None:
        raise LocalizedHTTPException(404, "plonkit_guide_missing", name=name)
    try:
        steps = guide_steps(guide, cc)
    except ValueError as exc:
        raise LocalizedHTTPException(502, "plonkit_unclassified_tips", diagnostic=str(exc)) from exc

    # Sections = what the Plonkit page shows: each step, plus each "divider" inside a step
    # (Landscape, Infrastructure...). A section is only listed once it has a clue we can import,
    # and `index` is where that first clue sits in `tips`.
    tips = []
    sections: list[dict] = []
    spotlight = False  # the section the clue being read belongs to is a "Spotlight" one
    for step_no, step in enumerate(steps, start=1):
        pending = _section_title(step, step_no)  # title waiting for its first importable clue
        for item in step.get("items") or []:
            kind = item.get("kind")
            if kind == "divider":
                pending = _title_of(item) or pending
                continue
            if kind != "tip":
                continue
            data = item.get("data") or {}
            image_url = (data.get("image") or {}).get("imageUrl")
            text = clean_text(data.get("text") or [])
            if not text or not image_url:
                continue  # nothing to import without text and a picture
            if pending is not None:
                sections.append({"step": len(sections) + 1, "title": pending, "index": len(tips)})
                spotlight = bool(SPOTLIGHT_RE.search(pending))
                pending = None
            tags = item.get("tags") or []
            category, title, location = classify_full(text, category_for(text, tags), name)
            tips.append(
                {
                    "id": item.get("id") or uuid4().hex[:8],
                    "step": step_no,
                    "text": text,
                    "tags": item.get("tags") or [],
                    "image_url": image_url,
                    "link": _find_link(data),
                    "spotlight": spotlight,
                    "links": _find_links(data) if spotlight else [],
                    "category": category,
                    "title": title,
                    "location": location,
                }
            )
    if not tips:
        raise LocalizedHTTPException(404, "plonkit_no_clues", name=name)

    # From the first "Regional ..." or "Spotlight" section on, every clue is expected to be regional.
    reg_from = next(
        (
            x["index"]
            for x in sections
            if re.match(r"\s*(?:region|regional)\b", x["title"], re.IGNORECASE)
            or SPOTLIGHT_RE.search(x["title"])
        ),
        None,
    )

    token = uuid4().hex
    s = {
        "cc": cc,
        "page_url": page_url,
        "tips": tips,
        "tasks": {},
        "meta": {},
        "lock": asyncio.Lock(),
        "wait_until": 0.0,
        "reg_from": reg_from,
        "last": time.monotonic(),  # when Plonkit was last called
    }
    s["warm"] = asyncio.create_task(_warm(ctx, cc))
    _SESSIONS[token] = s
    while len(_SESSIONS) > MAX_SESSIONS:
        _close(_SESSIONS.popitem(last=False)[1])
    clues = [
        {"index": i, "category": t["category"], "title": t["title"]} for i, t in enumerate(tips)
    ]
    return {"token": token, "total": len(tips), "sections": sections, "clues": clues}


@router.get("/import/plonkit/{token}/wait")
async def plonkit_wait(token: str):
    """Seconds left before the next clue can be downloaded."""
    s = _SESSIONS.get(token)
    if s is None:
        raise LocalizedHTTPException(410, "import_expired")
    return {"seconds": max(0, math.ceil(s["wait_until"] - time.time()))}


@router.get("/import/plonkit/{token}/{index}")
async def plonkit_clue(token: str, index: int):
    s = _SESSIONS.get(token)
    if s is None:
        raise LocalizedHTTPException(410, "import_expired")
    n = len(s["tips"])
    if not 0 <= index < n:
        raise LocalizedHTTPException(404, "no_such_clue")
    tip = s["tips"][index]
    category = tip["category"]
    return {
        "index": index,
        "total": n,
        "id": tip["id"],
        "step": tip["step"],
        "info": tip["text"],
        "category": category,
        "location": tip["location"] or DEFAULT_LOCATION.get(category, "Anywhere"),
        "source": f"{s['page_url']}#{tip['step']}",
        "link": tip["link"],
        "spotlight": tip["spotlight"],
        "links": tip["links"],
        "zone": s["reg_from"] is not None and index >= s["reg_from"],
    }


@router.get("/import/plonkit/{token}/{index}/image")
async def plonkit_image(token: str, index: int, request: Request):
    """Downloads the clue's Plonkit image (only now, when it is needed) and returns it."""
    ctx = get_ctx(request)
    s = _SESSIONS.get(token)
    if s is None:
        raise LocalizedHTTPException(410, "import_expired")
    if not 0 <= index < len(s["tips"]):
        raise LocalizedHTTPException(404, "no_such_clue")
    for j in [j for j in s["tasks"] if j != index]:  # clues the user already moved away from
        s["tasks"].pop(j).cancel()
    cur = _task(ctx, s, index)
    meta = s["meta"][index]
    waiter = asyncio.ensure_future(meta["ev"].wait())
    try:  # answer as soon as the size is known (or the download ended): the body follows
        await asyncio.wait({waiter, cur}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        waiter.cancel()
    if cur.cancelled():
        raise LocalizedHTTPException(409, "superseded")
    headers = {}
    if meta["size"]:
        headers = {"X-Image-Width": str(meta["size"][0]), "X-Image-Height": str(meta["size"][1])}
    if cur.done():
        res = cur.result()
        if "error" in res:
            s["tasks"].pop(index, None)
            raise LocalizedHTTPException(502, "plonkit_image_failed", diagnostic=res["error"])
        return Response(res["data"], media_type=res["media"], headers=headers)

    async def body():
        try:
            res = await cur
        except asyncio.CancelledError:
            if cur.cancelled():
                msg = "Superseded"
                raise RuntimeError(msg) from None
            raise
        if "error" in res:
            s["tasks"].pop(index, None)
            raise RuntimeError(res["error"])
        yield res["data"]

    return StreamingResponse(body(), media_type=meta["media"], headers=headers)


@router.delete("/import/plonkit/{token}")
async def plonkit_stop(token: str):
    s = _SESSIONS.pop(token, None)
    if s:
        _close(s)
    return {"ok": True}
