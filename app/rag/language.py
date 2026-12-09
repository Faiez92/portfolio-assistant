"""Tiny French/English detector for the question (the site's two languages).

Small models tend to answer in the language of the surrounding prompt
(French excerpts, English rules) instead of the question's, so the detected
language is stated explicitly in the prompt. Anything ambiguous returns None.
"""

from __future__ import annotations

import re
from typing import Literal

Language = Literal["fr", "en"]

_FR = set(
    "le la les un une des du de d l est sont il elle a ai avez quel quelle quels quelles "
    "quand comment pourquoi où ou et en au aux avec pour sur dans son sa ses ce cette "
    "qui que quoi pas ne t-il a-t-il est-il peut parle travaille expérience formation "
    "disponible prétentions salariales encadré équipe toutes tes ton vos votre".split()
)
_EN = set(
    "the a an is are was does do did has have had he his him what which when where who why "
    "how can could would will of to in on with for and or any about experience open work "
    "speak know write function that this your you me tell".split()
)
_FR_CHARS = re.compile(r"[éèêàâùûçôîœ]", re.IGNORECASE)
_WORD = re.compile(r"[a-zà-ÿœ'-]+", re.IGNORECASE)


def detect_language(text: str) -> Language | None:
    words = [w.strip("'-") for w in _WORD.findall(text.lower())]
    words = [p for w in words for p in re.split(r"['’]", w) if p]
    fr = sum(w in _FR for w in words) + (1 if _FR_CHARS.search(text) else 0)
    en = sum(w in _EN for w in words)
    if fr > en:
        return "fr"
    if en > fr:
        return "en"
    return None
