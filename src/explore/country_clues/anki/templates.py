"""templates.py — The note types' own templates (note_types/<folder>/), filled in the way Anki fills them."""

import html
import re
from pathlib import Path

NOTE_TYPES = Path(__file__).parent / "note_types"
_FIELD = re.compile(r"\{\{([^{}]+)\}\}")
_TAGS = re.compile(r"<[^>]*>")


def note_type(folder: str) -> dict[str, str]:
    """{front, back, css} of a note type."""
    base = NOTE_TYPES / folder
    return {
        "front": (base / "front_template.html").read_text(encoding="utf-8"),
        "back": (base / "back_template.html").read_text(encoding="utf-8"),
        "css": (base / "styling.css").read_text(encoding="utf-8"),
    }


def fill(template: str, fields: dict[str, str], front_side: str = "") -> str:
    """The template with {{Field}}, {{text:Field}} (no HTML) and {{FrontSide}} replaced."""

    def one(m: re.Match) -> str:
        key = m.group(1).strip()
        if key == "FrontSide":
            return front_side
        if key.startswith("text:"):
            return html.unescape(_TAGS.sub("", fields.get(key[5:], "")))
        return fields.get(key, "")

    return _FIELD.sub(one, template)


def sides(folder: str, fields: dict[str, str]) -> dict[str, str]:
    """{front, back, css}: both sides of the card as Anki shows them (the back repeats the front)."""
    nt = note_type(folder)
    front = fill(nt["front"], fields)
    return {"front": front, "back": fill(nt["back"], fields, front), "css": nt["css"]}
