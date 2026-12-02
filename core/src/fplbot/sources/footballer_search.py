"""Footballers by name (ticket 29), over the Footballers ``FplSource.reference()`` parses from
the in-memory ``bootstrap-static``. This module never stores anything.

Name search is accent- and case-insensitive and follows the prototype's "contains" match, with
one refinement for a full-size Footballer list: if any Footballer matches word by word (every
typed word starts a word of his name: "aurelio", "a mensah", "nunez"), only those count; a plain
substring match ("ensa") is the fallback.
"""

import re
import unicodedata
from collections.abc import Iterable, Sequence

from fplbot.sources.fpl import FplFootballer

_WORD = re.compile(r"[a-z0-9]+")
# Letters Unicode doesn't decompose into a plain letter and an accent (casefolded forms; casefold
# itself turns ß into ss).
_PLAIN = str.maketrans(
    {
        "ø": "o",
        "ł": "l",
        "đ": "d",
        "ð": "d",
        "ħ": "h",
        "\u0131": "i",
        "æ": "ae",
        "œ": "oe",
        "þ": "th",
    }
)


def search(footballers: Iterable[FplFootballer], query: str) -> list[FplFootballer]:
    """Footballers whose name matches ``query``, in the given order."""
    typed = _fold(query)
    typed_words = _WORD.findall(typed)
    if not typed_words:
        return []
    candidates = list(footballers)
    by_words = [f for f in candidates if _starts_words(typed_words, _words(f))]
    if by_words:
        return by_words
    compact = "".join(typed_words)
    return [f for f in candidates if any(compact in "".join(_WORD.findall(n)) for n in _names(f))]


def mentioned(footballers: Iterable[FplFootballer], text: str) -> list[FplFootballer]:
    """The Footballers ``text`` may be talking about (ticket 57's ``/note``): those whose short
    name or surname appears whole in it, then those sharing a word of three letters or more
    with either; each group in the given order. Generous on purpose: Claude does the reading."""
    words = _WORD.findall(_fold(text))
    said, sentence = set(words), f" {' '.join(words)} "
    whole: list[FplFootballer] = []
    partly: list[FplFootballer] = []
    for footballer in footballers:
        names = [_WORD.findall(_fold(n)) for n in (footballer.web_name, footballer.second_name)]
        if any(name and f" {' '.join(name)} " in sentence for name in names):
            whole.append(footballer)
        elif any(len(word) >= 3 and word in said for name in names for word in name):
            partly.append(footballer)
    return [*whole, *partly]


def _names(footballer: FplFootballer) -> tuple[str, str]:
    return _fold(footballer.web_name), _fold(footballer.full_name)


def _words(footballer: FplFootballer) -> list[str]:
    return [word for name in _names(footballer) for word in _WORD.findall(name)]


def _starts_words(typed: Sequence[str], words: Sequence[str]) -> bool:
    return all(any(word.startswith(t) for word in words) for t in typed)


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    bare = "".join(c for c in decomposed if not unicodedata.combining(c))
    return bare.casefold().translate(_PLAIN)
