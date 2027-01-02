"""regional.py — The regional Anki card: map selection."""

import base64
import html
import re
from dataclasses import dataclass
from pathlib import Path

import geopandas as gpd
import shapely
from fastapi import HTTPException

from src.explore.country_clues.anki.cards.national import img_tag
from src.explore.country_clues.anki.svg_creator.base_map import BaseMapError, ensure_base_svg
from src.explore.country_clues.anki.svg_map import _polygons, hide_regions
from src.explore.country_clues.anki.templates import note_type, sides
from src.explore.country_clues.category_images import clean_name
from src.explore.country_clues.clues import CATEGORY_IMG_RE, CLUES_DIR
from src.explore.country_clues.edit_mode.uploads.geospatial_files import thicken
from src.i18n.errors import LocalizedHTTPException
from src.shared.paths import DATA_DIR

MAPS_DIR = DATA_DIR / "maps"  # base country maps: {CC}.svg (made by country_to_svg)

# category tag -> how it reads after "these"
THINGS = {
    "Architecture": "buildings", "Phone Numbers": "phone numbers", "Postal Codes": "postal codes",
    "Landscape": "landscapes", "Vegetation": "plants", "Infrastructure": "infrastructure features",
    "Vehicle": "vehicles", "License Plate": "license plates", "Flags": "flags", "Roads": "roads",
    "Subdivision Names": "subdivision names", "Cities": "cities", "Agriculture": "crops",
    "Soil": "soils", "Brand": "brands", "Language": "languages", "Script": "scripts",
    "Road Sign": "road signs", "Electricity Pole": "electricity poles", "Bollard": "bollards",
    "National Parks": "national parks", "Biome": "biomes", "Religion": "religious features",
    "Animals": "animals", "Google Car": "Google cars", "Copyright": "copyright marks",
    "Camera Generation": "camera generations", "Camera": "camera traits",
    "Coverage": "coverage features",
}  # fmt: skip


# {kind: (note type in Anki, its folder in note_types/, its fields in the order of the template)}
MODELS = {
    "single": (
        "Single Map Selection",
        "single_map_selection",
        ["Question", "SvgFile", "Answer", "Highlight"],
    ),
    "multiple": (
        "Multiple Map Selection",
        "multiple_map_selection",
        ["Question", "SvgFile", "Answers", "Highlight"],
    ),
}
HIGHLIGHT = (
    "@@HIGHLIGHT@@"  # stands for the Highlight field in the preview, which the page fills in
)


@dataclass
class Areas:
    """What the person chose to do with the clue's stains. None / False = everything, as one."""

    shades: list[int] | None = None  # the shades that are part of the map
    separate_shades: bool = False  # each shade is its own stain, not all of them one
    clusters: bool = False  # each cluster of polygons is its own area, not all of them one
    area: str | None = None  # the named area a map-only clue's card is about


def _read(cc: str, clue: dict, no_polygons: str) -> tuple[dict, dict[int, object], dict[str, tuple]]:
    """({name: lon/lat geometry}, {shade: lon/lat geometry}, {name: extra}): named areas, stains, the areas' extras."""
    thin = clue.get("lines") or clue.get("points")
    if thin and not clue.get("polygons"):
        lines = gpd.read_parquet(CLUES_DIR / cc / thin).geometry.to_numpy()
        return {}, {0: thicken(lines, clue.get("geo_size"))}
    name = clue.get("polygons")
    if not name:
        raise HTTPException(422, no_polygons)
    gdf = gpd.read_parquet(CLUES_DIR / cc / name)
    geoms = shapely.make_valid(gdf.geometry.to_numpy())
    if "name" in gdf.columns:
        names = gdf["name"].fillna("").astype(str).str.strip().to_numpy()
        extras: dict[str, tuple] = {}  # name -> (image file, blurred)
        if "extra" in gdf.columns:
            blurs = gdf["extra_blur"].eq(True) if "extra_blur" in gdf.columns else [False] * len(gdf)
            for n, e, b in zip(names, gdf["extra"].fillna("").astype(str), blurs, strict=True):
                if e and n not in extras:
                    extras[n] = (e, bool(b))
        return {n: shapely.union_all(geoms[names == n]) for n in dict.fromkeys(names)}, {}, extras
    if "shade" in gdf.columns:
        shades = gdf["shade"].fillna(0).astype(int).to_numpy()
        return (
            {},
            {int(v): shapely.union_all(geoms[shades == v]) for v in sorted(set(shades.tolist()))},
            {},
        )
    return {}, {0: shapely.union_all(geoms)}, {}


def regional_card(
    cc: str,
    country: str,
    tags: list[str],
    clue: dict,
    local,
    category: str,
    no_polygons: str,
    area_missing: str,
    areas: Areas,
    stem: str,
) -> dict:
    """The regional card: pick on the map where the clue's picture can be found.

    One area is a Single Map Selection, more than one a Multiple Map Selection. A map-only clue (named areas,
    no picture) is always a Single Map Selection about the one area in `areas.area`: the area's own image, or
    its name where the image would be. Without an area the card is only a stub (`svg` is None).
    """
    named, by_shade, extras = _read(cc, clue, no_polygons)
    question = (
        f"In which region of {country} can you find these {THINGS.get(category, 'features')}?"
    )
    by_area = bool(named) and not clue.get("image")
    area = (areas.area or "").strip()
    if by_area and not area:
        return {
            "tags": tags,
            "cc": cc,
            "reg": True,
            "by_area": True,
            "area": None,
            "multi": False,
            "question": question,
            "answer": "",
            "image": None,
            "label": None,
            "svg": None,
            "stem": stem,
            "options": None,
        }
    chosen = [s for s in by_shade if areas.shades is None or s in areas.shades] or list(by_shade)
    pieces = [by_shade[s] for s in chosen]
    stains = pieces if areas.separate_shades else [shapely.union_all(pieces)] if pieces else []
    try:
        svg, ids, info = hide_regions(
            ensure_base_svg(cc, local, MAPS_DIR), named, stains, areas.clusters
        )
    except (BaseMapError, ValueError) as e:
        raise LocalizedHTTPException(422, "anki_map_failed", diagnostic=str(e)) from e
    image = clue.get("image")
    blur = bool(clue.get("blur"))
    label = None
    if by_area:
        if area not in info["named"]:
            raise HTTPException(422, area_missing)
        ids = [info["named"][area]]
        file, blur = extras.get(area, ("", False))
        image = (
            file if CATEGORY_IMG_RE.fullmatch(file) and (CLUES_DIR / cc / file).is_file() else None
        )
        label = None if image else area
        stem = f"{stem}_{clean_name(area)}"
    options = None
    if not named:
        options = {
            "shades": [
                {"id": s, "polygons": len(_polygons(g)), "on": s in chosen}
                for s, g in by_shade.items()
            ]
            if len(by_shade) > 1
            else [],
            "separate_shades": areas.separate_shades and len(chosen) > 1,
            "splittable": any(n > 1 for n in info["clusters"]),  # clusters would change the result
            "clusters": areas.clusters,
        }
    return {
        "tags": tags,
        "cc": cc,
        "reg": True,
        "by_area": by_area,
        "area": area if by_area else None,
        "multi": len(ids) > 1,
        "question": question,
        "answer": "\n".join(ids),
        "image": image,
        "blur": blur,
        "label": label,
        "svg": svg,
        "stem": stem,
        "options": options,
    }


def regional_fields(card: dict, question: str, svg_name: str, highlight: str) -> dict[str, str]:
    """The note's fields, by the names the templates use."""
    multi = card["multi"]
    return {
        "Question": question,
        "SvgFile": f'<img src="{svg_name}">',
        "Answers" if multi else "Answer": "<br>".join(
            html.escape(x) for x in card["answer"].splitlines()
        ),
        "Highlight": highlight,
    }


def question_html(card: dict, text: str, image_name: str) -> str:
    """The Question field: the question (already HTML), and the clue's picture (or its area's name) under it."""
    if card["image"]:
        return f'{text}<br>{img_tag(image_name, card["blur"])}'
    if card.get("label"):
        return f"{text}<br><b>{html.escape(card['label'])}</b>"
    return text


def regional_preview(card: dict, svg_name: str, image_name: str) -> dict:
    """Both sides of the card as Anki shows them; the person's question goes where `data-edit` says."""
    kind = "multiple" if card["multi"] else "single"
    model, folder, _ = MODELS[kind]
    question = question_html(card, '<span data-edit="question"></span>', image_name)
    return {**sides(folder, regional_fields(card, question, svg_name, HIGHLIGHT)), "model": model}


def _field(fields: list[str], name: str) -> str:
    if name not in fields:
        raise LocalizedHTTPException(422, "anki_field_missing", name=name)
    return name


async def _add_regional(anki, deck: str, card: dict, body) -> None:
    """Map selection note (Single / Multiple Map Selection). The note type is created only if it doesn't exist."""
    model, folder, fields = MODELS["multiple" if card["multi"] else "single"]
    nt = note_type(folder)
    await anki.ensure_deck(deck)
    await anki.ensure_model(
        model,
        fields,
        [{"Name": "Card 1", "Front": nt["front"], "Back": nt["back"]}],
        nt["css"],
    )
    names = await anki.model_fields(model)
    question = (body.question or "").strip() or card["question"]
    stem = card["stem"]
    image_name = ""
    if card["image"]:
        image_name = f"{stem}{Path(card['image']).suffix}"
        data = (CLUES_DIR / card["cc"] / card["image"]).read_bytes()
        await anki.store_media(image_name, base64.b64encode(data).decode())
    taken = await anki.media_names(f"{stem}_*.svg")
    used = {
        int(m.group(1)) for x in taken if (m := re.fullmatch(re.escape(stem) + r"_(\d+)\.svg", x))
    }
    svg_name = f"{stem}_{next(n for n in range(1, len(used) + 2) if n not in used)}.svg"
    await anki.store_media(svg_name, base64.b64encode(card["svg"].encode("utf-8")).decode())
    values = regional_fields(
        card,
        question_html(card, html.escape(question), image_name),
        svg_name,
        str(body.highlight).lower(),
    )
    await anki.add_note(
        deck,
        model,
        {_field(names, k): v for k, v in values.items()},
        card["tags"],
    )
