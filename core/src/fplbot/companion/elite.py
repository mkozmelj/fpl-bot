"""The Elite sample: random managers of the top 1k, 10k or 100k and the Squad each takes into
the next Gameweek, one request a second.

Ranks are drawn at random, so the sample is a simple random one. Every Squad read is kept
(``KeptSample``), with the standings pages that say who holds which rank. A run therefore only
reads what is missing: a stopped run resumes, and a larger ``--sample`` adds to the Squads
already kept (new ranks drawn from those not yet sampled keep the whole a simple random sample).
Asking for the whole cohort reads every team, which leaves no sampling error.

What cannot be kept is the next Gameweek: FPL shows a Gameweek's picks only after its deadline,
so each Gameweek needs its own sample.

A team that played its Free Hit is counted with the Squad before it, as it goes back to that
one; the Chip itself still counts in the Chip shares.
"""

import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from fplbot.advice.elite import EliteTally, Stratum, figures
from fplbot.companion.files import DataDir
from fplbot.companion.squads import advised_squad
from fplbot.sources.fpl import (
    STANDINGS_PAGE_SIZE,
    FplError,
    FplPick,
    FplPicks,
    FplSource,
    FplUnexpectedStatus,
    LeagueKind,
)
from fplbot.store.elite import EliteFigures

OVERALL_LEAGUE = 314  # FPL's "Overall" classic league: every team, in overall-rank order
COHORTS = {"1k": 1_000, "10k": 10_000, "100k": 100_000}
DEFAULT_SAMPLE = 1_000  # a tenth of the top 10k: shares within about 3 points

type Draw = Callable[[Sequence[int], int], Sequence[int]]
type Progress = Callable[[str], None]


def random_draw(items: Sequence[int], n: int) -> Sequence[int]:
    return random.SystemRandom().sample(items, n)


@dataclass(frozen=True)
class SampledSquad:
    rank: int  # the place in the standings it was drawn at
    entry: int
    squad: FplPicks  # the deadline it was picked at, the Chip played at the last deadline


class KeptSample:
    """One cohort's sample for a Gameweek, in the data directory: the Squads read so far and
    the standings pages read to find them."""

    def __init__(self, files: DataDir, season: str, gameweek: int, cohort: str) -> None:
        self._files = files
        self._squads = f"{season}/elite/gw{gameweek}-{cohort}-squads.jsonl"
        self._pages = f"{season}/elite/gw{gameweek}-{cohort}-standings.jsonl"

    def squads(self) -> list[SampledSquad]:
        return [
            SampledSquad(
                r["rank"],
                r["entry"],
                FplPicks(
                    r["gameweek"],
                    r["chip"],
                    tuple(FplPick(f, s, m, bool(c), bool(v)) for f, s, m, c, v in r["picks"]),
                ),
            )
            for r in self._files.lines(self._squads)
        ]

    def add(self, sampled: SampledSquad) -> None:
        squad = sampled.squad
        picks = [
            [p.footballer_id, p.slot, p.multiplier, int(p.is_captain), int(p.is_vice_captain)]
            for p in squad.picks
        ]
        self._files.append(
            self._squads,
            {
                "rank": sampled.rank,
                "entry": sampled.entry,
                "gameweek": squad.gameweek,
                "chip": squad.active_chip,
                "picks": picks,
            },
        )

    def pages(self) -> dict[int, list[int]]:
        return {r["page"]: r["entries"] for r in self._files.lines(self._pages)}

    def add_page(self, page: int, entries: Sequence[int]) -> None:
        self._files.append(self._pages, {"page": page, "entries": list(entries)})

    def clear(self) -> None:
        self._files.remove(self._squads)
        self._files.remove(self._pages)


async def sample_elite(
    fpl: FplSource,
    cohort: str,
    gameweek: int,
    target: int,
    kept: KeptSample,
    *,
    progress: Progress,
    draw: Draw = random_draw,
) -> EliteFigures:
    """``cohort``'s shares going into the Gameweek after ``gameweek``, from the Squads kept plus
    as many new ones as ``target`` still needs. If FPL fails with at least half the sample read,
    those are used and the figures marked partial; the next run carries on from there."""
    size = COHORTS[cohort]
    target = min(target, size)
    squads = kept.squads()
    partial = False
    missing = target - len(squads)
    if missing > 0:
        sampled = {s.rank for s in squads}
        free = [rank for rank in range(1, size + 1) if rank not in sampled]
        chosen = draw(free, min(missing, len(free)))
        progress(
            f"Sampling the top {cohort}: {len(squads)} Squads kept, {len(chosen)} to read, "
            f"about {len(chosen) * 1.3 / 60:.0f} min"
        )
        try:
            await _read(fpl, gameweek, chosen, squads, kept, progress)
        except FplError:
            if 2 * len(squads) < target:
                raise
            partial = True
    if not squads:
        raise FplUnexpectedStatus(404)
    tally = EliteTally()
    for sampled_squad in squads:
        tally.add(sampled_squad.squad)
    return figures(cohort, gameweek, [Stratum(tally, size, target)], partial=partial)


async def _read(
    fpl: FplSource,
    gameweek: int,
    ranks: Sequence[int],
    squads: list[SampledSquad],
    kept: KeptSample,
    progress: Progress,
) -> None:
    """Read the team at each of ``ranks`` into ``squads`` and ``kept``, one at a time."""
    pages = kept.pages()
    seen = {s.entry for s in squads}
    for read, rank in enumerate(ranks, start=1):
        number, index = divmod(rank - 1, STANDINGS_PAGE_SIZE)
        number += 1
        if number not in pages:
            table = await fpl.standings(LeagueKind.CLASSIC, OVERALL_LEAGUE, number)
            if table is None:
                raise FplUnexpectedStatus(404)
            pages[number] = [row.entry_id for row in table.rows]
            kept.add_page(number, pages[number])
        entry = pages[number][index] if index < len(pages[number]) else None
        if entry is not None and entry not in seen:
            squad = await advised_squad(fpl, entry, gameweek)
            if squad is not None:
                sampled = SampledSquad(
                    rank, entry, FplPicks(squad.gameweek, squad.chip, squad.picks)
                )
                kept.add(sampled)
                squads.append(sampled)
                seen.add(entry)
        if read % 50 == 0:
            progress(f"{read} of {len(ranks)} read")
