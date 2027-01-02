"""national.py — The national Anki card: "From which country is this X?" or its inverse."""

import html


def img_tag(name: str, blur: bool) -> str:
    """The card's picture. A blurred one shows on hover or tap, and is clear on the answer side."""
    if not blur:
        return f'<img src="{name}">'
    show = "this.style.filter='none'"
    answer = "document.getElementById('answer')"
    return (
        f'<img src="{name}" style="filter:blur(24px);clip-path:inset(0)" '
        f'onmouseenter="{show}" onclick="{show}" '
        f"onmouseleave=\"if(!{answer})this.style.filter='blur(24px)'\" "
        f'onload="if({answer}){show}">'
    )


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
        "blur": bool(clue.get("blur")),
        "stem": stem,
    }


def national_preview(card: dict, invert: bool, image_name: str) -> dict:
    """Both sides of the built-in note type as Anki shows them (Basic, or Basic (type in the answer))."""
    front = '<span data-edit="question"></span>'
    if card["image"]:
        front += "<br>" + img_tag(image_name, card["blur"])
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
