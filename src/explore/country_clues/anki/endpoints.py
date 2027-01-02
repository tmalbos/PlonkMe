"""endpoints.py — Send one clue to Anki: national ("From which country is this X?" or its inverse) or regional (map selection)."""

import base64
import html
import re
import zlib
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from src.api.deps import get_ctx
from src.explore.country_clues.anki.anki_connect import AnkiNotRunningError
from src.explore.country_clues.anki.cards.national import (
    img_tag,
    national_card,
    national_preview,
)
from src.explore.country_clues.anki.cards.regional import (
    MODELS,
    Areas,
    _add_regional,
    regional_card,
    regional_preview,
)
from src.explore.country_clues.clues import CLUES_DIR, _cc, _load
from src.explore.country_clues.edit_mode.auto_fillers.tags import GENERAL_TAGS
from src.i18n.errors import LocalizedHTTPException
from src.i18n.lang import t

router = APIRouter()

DECK = "GeoGuessr"
TYPE_MODEL = "Basic (type in the answer)"
BASIC_MODEL = "Basic"


async def _models(anki) -> dict[str, tuple[str, str, str] | None]:
    """The two built-in note types as (name, front field, back field).

    Anki stores the names (and field names) in the language the collection was created in, so the
    English names are tried first and otherwise the note types are recognised by their structure.
    """
    names = await anki.model_names()
    found: dict[str, tuple[str, str, str] | None] = {"type": None, "basic": None}
    for kind, english in (("type", TYPE_MODEL), ("basic", BASIC_MODEL)):
        if english in names:
            fields = await anki.model_fields(english)
            if len(fields) == 2:
                found[kind] = (english, fields[0], fields[1])
    for name in names:
        if all(found.values()):
            break
        fields = await anki.model_fields(name)
        if len(fields) != 2:
            continue
        templates = await anki.model_templates(name)
        if len(templates) != 1:
            continue
        text = "".join(str(v) for t in templates.values() for v in t.values())
        if "{{cloze:" in text:
            continue
        kind = "type" if "{{type:" in text else "basic"
        if found[kind] is None:
            found[kind] = (name, fields[0], fields[1])
    return found


def _rich(text: str) -> str:
    """The clue's **bold** / *italic* / __underline__ / [link](url) text as HTML."""
    s = html.escape(text)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"__(.+?)__", r"<u>\1</u>", s)
    s = re.sub(r"\*(.+?)\*", r"<i>\1</i>", s)
    s = re.sub(r"\[([^\]]+)\]\((https?://[^\s)]+)\)", r'<a href="\2">\1</a>', s)
    return s.replace("\n", "<br>")


def _stem(cc: str, reg: bool, cat: str, clue: dict) -> str:
    """The name the clue's files have in Anki: ar_regional_phone_numbers_00003 (the number is the clue's own)."""
    key = re.sub(r"[^a-z0-9]+", "_", cat.lower()).strip("_") or "clue"
    num = next(
        (
            m.group(1)
            for f in (clue.get(k) for k in ("image", "polygons", "lines", "points", "csv"))
            if f and (m := re.search(r"_(\d{5})\.", str(f)))
        ),
        f"{zlib.crc32(str(clue.get('id')).encode()) % 100000:05d}",
    )
    return f"{cc.lower()}_{'regional' if reg else 'national'}_{key}_{num}"


async def _card(
    request: Request, cc: str, clue_id: str, invert: bool, areas: Areas | None = None
) -> dict:
    cc = _cc(cc)
    clue = next((c for c in _load(cc) if c.get("id") == clue_id), None)
    if clue is None:
        raise HTTPException(404, await t("anki.clue_not_found"))
    reg = clue.get("scope") == "reg"
    row = await get_ctx(request).db_adapter.fetch_one(
        "SELECT name FROM country WHERE code = $1", cc
    )
    country = row["name"] if row else cc
    cat = next((tag for tag in clue.get("tags", []) if tag in GENERAL_TAGS), "")
    cat_text = await t(f"anki.tags.{cat.lower()}") if cat else ""
    key = f"geo.countries.{cc}"
    country_text = await t(key)
    if country_text == key:
        country_text = country
    c_tag, k_tag = (
        "_".join(word[0].upper() + word[1:] for word in text.split())
        for text in (country_text, cat_text or "Clue")
    )
    scope = await t("anki.tagParts.regional" if reg else "anki.tagParts.national")
    tags = [
        f"{await t('anki.tagParts.country')}::{c_tag}::{scope}::{k_tag}",
        f"{await t('anki.tagParts.scope')}::{scope}",
        f"{await t('anki.tagParts.category')}::{k_tag}",
    ]
    stem = _stem(cc, reg, cat, clue)
    if reg:
        return await run_in_threadpool(
            regional_card,
            cc,
            country_text,
            tags,
            clue,
            get_ctx(request).local_geo,
            cat,
            await t("anki.no_polygons"),
            await t("anki.area_not_found"),
            areas or Areas(),
            stem,
        )
    what = cat_text
    kind = "national_inverse" if invert else "national_question"
    if not what:
        kind += "_generic"
    question = await t(f"anki.{kind}", what=what, country=country_text)
    return national_card(cc, country_text, tags, clue, invert, question, stem)


@router.get("/anki/decks")
async def anki_decks(request: Request):
    try:
        names = await get_ctx(request).anki_client.deck_names()
    except AnkiNotRunningError as e:
        raise HTTPException(503, await t("anki.not_reachable")) from e
    return {"decks": names if DECK in names else [DECK, *names], "default": DECK}


def _areas(
    shades: list[int] | None, separate_shades: bool, clusters: bool, area: str | None
) -> Areas:
    return Areas(shades=shades, separate_shades=separate_shades, clusters=clusters, area=area)


@router.get("/anki/preview/{cc}/{clue_id}")
async def anki_preview(
    cc: str,
    clue_id: str,
    request: Request,
    invert: bool = False,
    shades: str | None = None,
    separate_shades: bool = False,
    clusters: bool = False,
    area: str | None = None,
):
    """The card as Anki shows it. Nothing of the answer is in `front`; `back` has it."""
    picked = None if shades is None else [int(x) for x in shades.split(",") if x.strip().isdigit()]
    card = await _card(
        request, cc, clue_id, invert, _areas(picked, separate_shades, clusters, area)
    )
    stem = card["stem"]
    image_name = f"{stem}{Path(card['image']).suffix}" if card["image"] else ""
    out = {
        "cc": card["cc"],
        "tags": card["tags"],
        "question": card["question"],
        "image": card["image"],
        "image_name": image_name,
        "reg": bool(card.get("reg")),
        "by_area": bool(card.get("by_area")),
        "area": card.get("area"),
    }
    if card.get("by_area") and card["svg"] is None:
        return {**out, "model": MODELS["single"][0]}
    if card.get("reg"):
        svg_name = f"{stem}_1.svg"
        return {
            **out,
            **regional_preview(card, svg_name, image_name),
            "svg": card["svg"],
            "svg_name": svg_name,
            "options": card["options"],
        }
    return {
        **out,
        **national_preview(card, invert, image_name),
        "model": BASIC_MODEL if invert else TYPE_MODEL,
        "answer": card["answer"] if invert else "",
    }


class ExportBody(BaseModel):
    cc: str
    clue_id: str
    invert: bool = False
    highlight: bool = False
    deck: str = ""
    question: str | None = None
    answer: str | None = None
    shades: list[int] | None = None
    separate_shades: bool = False
    clusters: bool = False
    area: str | None = None
    tags: list[str] | None = None


@router.post("/anki/export")
async def anki_export(body: ExportBody, request: Request):
    card = await _card(
        request,
        body.cc,
        body.clue_id,
        body.invert,
        _areas(body.shades, body.separate_shades, body.clusters, body.area),
    )
    if card.get("by_area") and card["svg"] is None:
        raise HTTPException(422, await t("anki.no_area"))
    if body.tags is not None:  # the person's own list; Anki tags have no spaces
        card["tags"] = list(
            dict.fromkeys(re.sub(r"\s+", "_", x.strip()) for x in body.tags if x.strip())
        )
    anki = get_ctx(request).anki_client
    deck = body.deck.strip() or DECK
    try:
        if card.get("reg"):
            await _add_regional(anki, deck, card, body)
            return {"ok": True}
        found = (await _models(anki))["basic" if body.invert else "type"]
        if found is None:
            raise HTTPException(  # noqa: TRY301
                422, await t("anki.no_note_type")
            )
        model, front_field, back_field = found
        await anki.ensure_deck(deck)
        question = (body.question or "").strip() or card["question"]
        answer = (body.answer or "").strip() if body.invert else ""
        front = html.escape(question)
        if card["image"]:
            name = f"{card['stem']}{Path(card['image']).suffix}"
            data = (CLUES_DIR / card["cc"] / card["image"]).read_bytes()
            await anki.store_media(name, base64.b64encode(data).decode())
            front += "<br>" + img_tag(name, card["blur"])
        await anki.add_note(
            deck,
            model,
            {front_field: front, back_field: _rich(answer or card["answer"])},
            card["tags"],
        )
    except AnkiNotRunningError as e:
        raise HTTPException(503, await t("anki.not_reachable")) from e
    except HTTPException:
        raise
    except Exception as e:
        if "duplicate" in str(e).lower():
            raise HTTPException(409, await t("anki.duplicate")) from e
        raise LocalizedHTTPException(502, "anki_request_failed", diagnostic=str(e)[:150]) from e
    return {"ok": True}
