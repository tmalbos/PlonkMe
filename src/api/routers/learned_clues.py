"""learned_clues.py — Read and change which clues the user marked as learned."""

from fastapi import APIRouter, Request
from pydantic import BaseModel

from src.api.deps import get_ctx
from src.explore.country_clues import learned
from src.explore.country_clues.clues import ClueSource, _cc, _load
from src.explore.country_clues.prefix_groups import outline

router = APIRouter()


class LearnedBody(BaseModel):
    learned: bool
    parts: list[str] | None = None
    replace: bool = False


@router.get("/learned/{cc}")
def learned_list(cc: str):
    return learned.load().get(_cc(cc), [])


@router.put("/learned/{cc}/{clue_id}")
def learned_mark(cc: str, clue_id: str, body: LearnedBody):
    learned.mark(_cc(cc), clue_id, body.learned, body.parts, body.replace)
    return {"ok": True}


@router.get("/learned/{cc}/{clue_id}/parts")
def learned_parts(cc: str, clue_id: str, request: Request):
    """The areas of a map-only clue that can be learned one by one, per depth ([] for any other clue)."""
    code = _cc(cc)
    clue = next((c for c in _load(code) if str(c.get("id")) == clue_id), None)
    if not clue or clue.get("image"):
        return []
    levels = ClueSource(get_ctx(request).local_geo).part_levels(code, clue)
    return outline([(depth, [name for name, _ in areas if name]) for depth, areas in levels])
