"""national.py — The national Anki card: "From which country is this X?" or its inverse."""

import html


def national_card(
    cc: str, country: str, tags: list[str], clue: dict, invert: bool, question: str, stem: str
) -> dict:
    """The national card: name the country from the clue, or the clue from the country."""
    if invert:
        return {
            "tags": tags,
            "cc": cc,
            "question": question,
            "answer": clue["info"],
            "image": None,
            "stem": stem,
        }
    return {
        "tags": tags,
        "cc": cc,
        "question": question,
        "answer": country,
        "image": clue.get("image"),
        "stem": stem,
    }


def national_preview(card: dict, invert: bool, image_name: str) -> dict:
    """Both sides of the built-in note type as Anki shows them (Basic, or Basic (type in the answer))."""
    front = '<span data-edit="question"></span>'
    if card["image"]:
        front += f'<br><img src="{image_name}">'
    if invert:
        back = f'{front}<hr id="answer"><span data-edit="answer" data-rich></span>'
        return {
            "front": front,
            "back": back,
            "css": "",
        }
    typed = '<br><input id="typeans" type="text" autocomplete="off">'
    answer = f'<code id="typeans">{html.escape(card["answer"])}</code>'
    return {
        "front": front + typed,
        "back": f'{front}<hr id="answer">{answer}',
        "css": "",
    }
