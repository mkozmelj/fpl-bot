"""``/why``'s one Claude call: a short paragraph on advice the bot has already worked out.

Claude gets the task and the structured result (Footballer names, numbers and tags), nothing
about the Member. Its answer is kept only if it passes the numbers guard (``guard.py``).
"""

import json
import logging
from collections.abc import Collection, Mapping
from typing import Any

from fplbot.explain.claude import Claude
from fplbot.explain.guard import fault

log = logging.getLogger(__name__)

TASK = (
    "Task: in one short paragraph of plain prose, at most 90 words, explain to the manager why "
    "the advice below was given. It is already shown above your paragraph, so don't repeat it "
    "line by line. Tags say what a reason rests on: Evidence is Expected points (xP) and chances "
    "to start, Practice is what other managers do, Goal risk is the manager's Goal. Use only "
    "Footballer names and numbers found in the data, write numbers as digits exactly as given, "
    "and calculate no new ones."
)


async def narrate(
    claude: Claude,
    data: Mapping[str, Any],
    *,
    names: Collection[str],
    other_names: Collection[str],
) -> str | None:
    """Claude's paragraph on ``data``, or ``None``. ``names``: the Footballers ``data`` names;
    ``other_names``: every Footballer FPL knows, for the guard."""
    answer = await claude.text(f"{TASK}\n\nData:\n{json.dumps(data, ensure_ascii=False)}")
    if answer is None:
        return None
    if found := fault(answer, data, names, other_names):
        log.info("why answer dropped: %s", found.value)
        return None
    return answer
