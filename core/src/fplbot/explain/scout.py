"""Claude's Scout reading (spec 43, "Scout overrides"; ticket 56, and Member notes): one strict
call that turns text about Footballers into Scout overrides.

The caller states the task and what Claude is given (``data``), and which Footballer IDs that
data names. The reply is ``{"overrides": [...]}``, one entry per Footballer it changes:
``footballer_id``, ``minutes_change`` (minutes played if he starts, -90 to 90),
``start_probability_change`` (-1 to 1) and ``confidence`` (low, medium or high). A reply with
anything else (another shape, an ID outside the input or given twice, a number out of range) is
dropped whole and logged as a count. Nothing is retried.
"""

import json
import logging
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any

from fplbot.explain.api import JsonSchema
from fplbot.explain.claude import MAX_TOKENS, Claude

log = logging.getLogger(__name__)

CONFIDENCES = ("low", "medium", "high")
# Output tokens allowed per Footballer in the input, on top of ``MAX_TOKENS``.
TOKENS_PER_FOOTBALLER = 100

_ENTRY: dict[str, Any] = {
    "footballer_id": {"type": "integer", "description": "An id given in the data"},
    "minutes_change": {
        "type": "number",
        "description": "Change in the minutes he plays if he starts, from -90 to 90",
    },
    "start_probability_change": {
        "type": "number",
        "description": "Change in his probability of starting, from -1 to 1",
    },
    "confidence": {"type": "string", "enum": list(CONFIDENCES)},
}
SCHEMA: JsonSchema = {
    "type": "object",
    "properties": {
        "overrides": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": _ENTRY,
                "required": list(_ENTRY),
                "additionalProperties": False,
            },
        }
    },
    "required": ["overrides"],
    "additionalProperties": False,
}

# What every Scout task asks of the answer.
ANSWER = (
    "Answer with at most one override per Footballer, using only the footballer_id values in "
    "the data, and leave out any Footballer the text gives no reason to change. "
    "start_probability_change is the change in his probability of starting his club's next "
    "match (from -1 to 1; -0.25 is 25 percentage points less likely). minutes_change is the "
    "change in the minutes he plays if he does start (from -90 to 90). confidence says how "
    "clearly the text supports the change."
)


@dataclass(frozen=True)
class Suggestion:
    """One Footballer's changes as Claude gave them, for no particular Gameweek."""

    footballer_id: int
    start_probability_change: float  # -1 to 1
    minutes_change: float  # in minutes if started
    confidence: str  # "low", "medium" or "high"


async def ask(
    claude: Claude, task: str, data: Mapping[str, Any], *, footballers: Collection[int]
) -> list[Suggestion] | None:
    """Claude's overrides for ``data``, which names the ``footballers`` IDs. ``None``: nothing
    usable (Claude is off, the call failed, or the reply was dropped)."""
    prompt = f"{task} {ANSWER}\n\nData:\n{json.dumps(data, ensure_ascii=False)}"
    max_tokens = MAX_TOKENS + TOKENS_PER_FOOTBALLER * len(footballers)
    reply = await claude.structured(prompt, SCHEMA, max_tokens=max_tokens)
    return None if reply is None else _read(reply, footballers)


def _read(reply: Any, footballers: Collection[int]) -> list[Suggestion] | None:
    """``reply``, which matches ``SCHEMA``, as suggestions; ``None`` if any entry is invalid."""
    entries: list[dict[str, Any]] = reply["overrides"]
    seen: set[int] = set()
    invalid = 0
    for entry in entries:
        footballer = entry["footballer_id"]
        if (
            footballer not in footballers
            or footballer in seen
            or not -90 <= entry["minutes_change"] <= 90  # false for NaN too
            or not -1 <= entry["start_probability_change"] <= 1
        ):
            invalid += 1
        seen.add(footballer)
    if invalid:
        log.info("scout reply dropped: %d of %d entries invalid", invalid, len(entries))
        return None
    return [
        Suggestion(
            entry["footballer_id"],
            start_probability_change=float(entry["start_probability_change"]),
            minutes_change=float(entry["minutes_change"]),
            confidence=entry["confidence"],
        )
        for entry in entries
    ]
