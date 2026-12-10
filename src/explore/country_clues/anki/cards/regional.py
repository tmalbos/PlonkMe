"""regional.py — The regional Anki card: map selection."""

import base64
import html
from pathlib import Path

import geopandas as gpd
import shapely
from fastapi import HTTPException

from src.explore.country_clues.anki.svg_creator.base_map import BaseMapError, ensure_base_svg
from src.explore.country_clues.anki.svg_map import hide_regions, highlight
from src.explore.country_clues.clues import CLUES_DIR

MAPS_DIR = (
    Path(__file__).parents[5] / "data" / "maps"
)  # base country maps: {CC}.svg (made by country_to_svg)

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


def _regions(cc: str, clue: dict, no_polygons: str) -> dict:
    """{name: lon/lat geometry} of a regional clue with polygons; the name is "" for plain stains."""
    name = clue.get("polygons")
    if not name:
        raise HTTPException(422, no_polygons)
    gdf = gpd.read_parquet(CLUES_DIR / cc / name)
    geoms = shapely.make_valid(gdf.geometry.to_numpy())
    if "name" in gdf.columns:
        names = gdf["name"].fillna("").astype(str).str.strip().to_numpy()
        return {n: shapely.union_all(geoms[names == n]) for n in dict.fromkeys(names)}
    return {"": shapely.union_all(geoms)}


def regional_card(
    cc: str,
    country: str,
    tags: list[str],
    clue: dict,
    local,
    category: str,
    no_polygons: str,
) -> dict:
    """The regional card: pick on the map where the clue's picture can be found."""
    regions = _regions(cc, clue, no_polygons)
    try:
        svg, ids = hide_regions(ensure_base_svg(cc, local, MAPS_DIR), regions)
    except (BaseMapError, ValueError) as e:
        raise HTTPException(422, str(e)) from e
    return {
        "tags": tags,
        "cc": cc,
        "reg": True,
        "multi": len(ids) > 1,
        "question": f"In which region of {country} can you find these {THINGS.get(category, 'features')}?",
        "answer": "\n".join(ids),
        "answers": ids,
        "image": clue.get("image"),
        "svg": svg,
        "answer_svg": highlight(svg, ids),
    }


async def _add_regional(anki, deck: str, card: dict, body) -> None:
    """Map selection note (Single / Multiple Map Selection). The note type is created only if it doesn't exist."""
    multi = card["multi"]
    model = "Multiple Map Selection" if multi else "Single Map Selection"
    answer_field = "Answers" if multi else "Answer"
    await anki.ensure_deck(deck)
    await anki.ensure_model(
        model,
        ["Question", "SvgFile", answer_field, "Highlight"],
        [
            {
                "Name": "Card 1",
                "Front": "{{Question}}<br>{{SvgFile}}",
                "Back": "{{FrontSide}}<hr id=answer>{{" + answer_field + "}}",
            }
        ],
    )
    question = html.escape((body.question or "").strip() or card["question"])
    if card["image"]:
        image = f"clue_{card['cc']}_{card['image']}"
        data = (CLUES_DIR / card["cc"] / card["image"]).read_bytes()
        await anki.store_media(image, base64.b64encode(data).decode())
        question += f'<br><img src="{image}">'
    name = f"clue_{card['cc']}_{body.clue_id}.svg"
    await anki.store_media(name, base64.b64encode(card["svg"].encode("utf-8")).decode())
    await anki.add_note(
        deck,
        model,
        {
            "Question": question,
            "SvgFile": f'<img src="{name}">',
            answer_field: "<br>".join(html.escape(x) for x in card["answer"].splitlines()),
            "Highlight": "true" if body.highlight else "false",
        },
        card["tags"],
    )
