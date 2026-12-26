"""learned_clues.py — Read and change which clues the user marked as learned."""

from fastapi import APIRouter
from pydantic import BaseModel

from src.explore.country_clues import learned
from src.explore.country_clues.clues import _cc

router = APIRouter()


class LearnedBody(BaseModel):
    learned: bool
    parts: list[str] | None = None


@router.get("/learned/{cc}")
def learned_list(cc: str):
    return learned.load().get(_cc(cc), [])


@router.put("/learned/{cc}/{clue_id}")
def learned_mark(cc: str, clue_id: str, body: LearnedBody):
    learned.mark(_cc(cc), clue_id, body.learned, body.parts)
    return {"ok": True}
