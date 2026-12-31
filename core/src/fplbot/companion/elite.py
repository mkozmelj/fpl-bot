"""A quick Elite sample: random standings pages of the top 1k, 10k or 100k, and a few random
managers from each, one request a second.

Smaller than the bot's own sampler (``jobs/elite.py``: about 4,400 requests), so its margin of
error is wider; it is stated with the figures. Managers next to each other in the standings are
no more alike than others of similar rank, so the sample is treated as a simple random one.
"""

import math
import random
from collections.abc import Callable, Sequence

from fplbot.advice.elite import EliteTally, Stratum, figures
from fplbot.sources.fpl import (
    STANDINGS_PAGE_SIZE,
    FplError,
    FplSource,
    FplUnexpectedStatus,
    LeagueKind,
)
from fplbot.store.elite import EliteFigures

OVERALL_LEAGUE = 314  # FPL's "Overall" classic league: every team, in overall-rank order
COHORTS = {"1k": 1_000, "10k": 10_000, "100k": 100_000}
DEFAULT_SAMPLE = 300
_PER_PAGE = 8

type Draw = Callable[[Sequence[int], int], Sequence[int]]
type Progress = Callable[[str], None]


def random_draw(items: Sequence[int], n: int) -> Sequence[int]:
    return random.SystemRandom().sample(items, n)


async def sample_elite(
    fpl: FplSource,
    cohort: str,
    gameweek: int,
    target: int,
    *,
    progress: Progress,
    draw: Draw = random_draw,
) -> EliteFigures:
    """``cohort``'s shares at ``gameweek``'s deadline. If FPL fails with at least half the
    sample read, those are used and the figures marked partial."""
    size = COHORTS[cohort]
    target = min(target, size)
    pages = range(1, math.ceil(size / STANDINGS_PAGE_SIZE) + 1)
    chosen = draw(pages, min(len(pages), math.ceil(target / _PER_PAGE)))
    per_page = math.ceil(target / len(chosen))
    progress(f"Sampling the top {cohort}: about {(len(chosen) + target) / 60:.0f} min")
    tally = EliteTally()
    partial = False
    try:
        entries: list[int] = []
        for number in chosen:
            table = await fpl.standings(LeagueKind.CLASSIC, OVERALL_LEAGUE, number)
            if table is None:
                raise FplUnexpectedStatus(404)
            rows = [row.entry_id for row in table.rows]
            entries += draw(rows, min(per_page, len(rows)))
        entries = list(draw(entries, min(target, len(entries))))
        for read, entry in enumerate(entries, start=1):
            squad = await fpl.picks(entry, gameweek)
            if squad is not None:
                tally.add(squad)
            if read % 50 == 0:
                progress(f"{read} of {len(entries)} Squads read")
    except FplError:
        if tally.size == 0 or 2 * tally.size < target:
            raise
        partial = True
    if tally.size == 0:
        raise FplUnexpectedStatus(404)
    return figures(cohort, gameweek, [Stratum(tally, size, target)], partial=partial)
