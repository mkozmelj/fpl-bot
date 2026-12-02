"""The numbers guard on ``/why`` prose (ticket 22): pure.

A paragraph is dropped if it runs over ``MAX_WORDS``, states a number the data doesn't hold, or
names a Footballer the data doesn't name. It errs towards dropping: the Member then gets the
template, which is always correct.

- **Numbers** are compared by size, so "6" is 6.0, "10,000" is "10k", and "3.5 behind" covers
  -3.5. Number words from two up count too ("one" is mostly a pronoun).
- **Footballers**: any other Footballer FPL knows, and any capitalised word inside a sentence
  that is neither in the data nor one of the bot's own terms (a name FPL doesn't know).
"""

import re
import unicodedata
from collections.abc import Collection, Iterator
from decimal import Decimal
from enum import StrEnum
from typing import Any, cast

MAX_WORDS = 120

# Capitalised words of the bot's own vocabulary, which the data needn't hold.
_TERMS = frozenset(
    re.findall(
        r"\w+",
        "baseline bench boost captain chip core def defender defenders elite evidence expected "
        "footballer footballers forward forwards fpl free fwd gameweek gameweeks gap gkp goal "
        "goalkeeper gw hit i league member mid midfielder midfielders mini overall points "
        "practice premier rank risk rival rivals squad sub triple vice xi xp",
    )
)
_UNITS = re.findall(
    r"\w+",
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen twenty",
)
_TENS = re.findall(r"\w+", "thirty forty fifty sixty seventy eighty ninety")
# "one" is left out: mostly a pronoun.
_NUMBER_WORDS: dict[str, Decimal] = (
    {word: Decimal(value) for value, word in enumerate(_UNITS) if word != "one"}
    | {word: Decimal(10 * tens) for tens, word in enumerate(_TENS, start=3)}
    | {"hundred": Decimal(100), "thousand": Decimal(1000)}
)
_NUMBER = re.compile(r"(\d+(?:,\d{3})*(?:\.\d+)?)(k(?![^\W\d_]))?")
_WORD = re.compile(r"[^\W\d_]+")
_SENTENCE_END = ".!?:\n"
# What may stand between the end of a sentence and the next one's first word.
_OPENERS = " \t\"'\u201c\u201d\u2018\u2019()\u2022*-"
# A name part shorter than this ("B." of "B.Fernandes") is not a way of naming him.
_SHORTEST_NAME_PART = 3


class Fault(StrEnum):
    TOO_LONG = "too many words"
    NUMBER = "a number not in the data"
    FOOTBALLER = "a name not in the data"


def fault(
    answer: str, data: object, names: Collection[str], other_names: Collection[str]
) -> Fault | None:
    """What is wrong with ``answer`` as an explanation of ``data``. ``names``: the Footballers
    the data names. ``other_names``: every Footballer FPL knows (those in ``names`` may be
    repeated there)."""
    if len(answer.split()) > MAX_WORDS:
        return Fault.TOO_LONG
    strings = list(_strings(data))
    if not _numbers(answer) <= _numbers(" ".join(strings)):
        return Fault.NUMBER
    if _names_someone_else(_plain(answer), strings, names, other_names):
        return Fault.FOOTBALLER
    return None


def _strings(data: object) -> Iterator[str]:
    """Every value in ``data``, as text (keys are ours, not data)."""
    if isinstance(data, dict):
        for value in cast(dict[str, Any], data).values():
            yield from _strings(value)
    elif isinstance(data, list | tuple):
        for value in cast(list[object], data):
            yield from _strings(value)
    elif data is not None and not isinstance(data, bool):
        yield str(data)


def _numbers(text: str) -> set[Decimal]:
    found = {
        Decimal(digits.replace(",", "")) * (1000 if thousands else 1)
        for digits, thousands in _NUMBER.findall(text)
    }
    return found | {
        _NUMBER_WORDS[word]
        for word in (w.casefold() for w in _WORD.findall(text))
        if word in _NUMBER_WORDS
    }


def _plain(text: str) -> str:
    """Without accents, so that "Guehi" is "Guéhi"."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _names_someone_else(
    answer: str, strings: list[str], names: Collection[str], other_names: Collection[str]
) -> bool:
    allowed = {_plain(name) for name in names}
    parts = {p for name in allowed for p in _WORD.findall(name) if len(p) >= _SHORTEST_NAME_PART}
    rest = answer
    for name in (*sorted(allowed, key=len, reverse=True), *sorted(parts, key=len, reverse=True)):
        rest = _whole(name).sub(" _ ", rest)  # not a sentence end
    if any(
        _whole(other).search(rest)
        for other in {_plain(name) for name in other_names} - allowed
        if other
    ):
        return True
    known = _TERMS | {w.casefold() for s in strings for w in _WORD.findall(_plain(s))}
    return any(
        word[0][0].isupper()
        and word[0].casefold() not in known
        and not _starts_a_sentence(answer, word.start())
        for word in _WORD.finditer(answer)
    )


def _whole(name: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w){re.escape(name)}(?!\w)")


def _starts_a_sentence(text: str, at: int) -> bool:
    before = text[:at].rstrip(_OPENERS)
    return not before or before[-1] in _SENTENCE_END
