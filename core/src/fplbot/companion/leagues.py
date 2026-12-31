"""A Mini-league's table around the Manager, and the Squads of the Rivals to compare with."""

from dataclasses import dataclass

from fplbot.advice.rivals import NEAREST, all_rivals, nearest_rivals
from fplbot.companion.squads import AdvisedSquad, advised_squad
from fplbot.companion.world import CompanionError
from fplbot.sources.fpl import (
    STANDINGS_PAGE_SIZE,
    FplEntry,
    FplLeague,
    FplSource,
    FplStanding,
    LeagueKind,
)


@dataclass(frozen=True)
class Rival:
    standing: FplStanding
    squad: AdvisedSquad | None  # None if FPL has no picks for it


@dataclass(frozen=True)
class RivalView:
    league: FplLeague
    you: FplStanding
    rivals: tuple[Rival, ...]  # in table order


def chosen_league(entry: FplEntry, league_id: int | None) -> FplLeague:
    """The Mini-league asked for, else the first classic one, else the first."""
    leagues = entry.mini_leagues
    if league_id is not None:
        found = next((x for x in leagues if x.id == league_id), None)
        if found is None:
            raise CompanionError(f"Team {entry.id} is not in Mini-league {league_id}.")
        return found
    if not leagues:
        raise CompanionError(f"Team {entry.id} is in no Mini-league.")
    return next((x for x in leagues if x.kind is LeagueKind.CLASSIC), leagues[0])


async def rival_view(
    fpl: FplSource, entry: FplEntry, league: FplLeague, last_gameweek: int, *, everyone: bool
) -> RivalView:
    """The nearest Rivals above and below, or everyone read (at most a few pages' worth)."""
    rows = await _rows_around(fpl, entry, league)
    you = next(row for row in rows if row.entry_id == entry.id)
    rivals = all_rivals(rows, entry.id) if everyone else nearest_rivals(rows, entry.id) or ()
    return RivalView(
        league,
        you,
        tuple([Rival(r, await advised_squad(fpl, r.entry_id, last_gameweek)) for r in rivals]),
    )


async def _rows_around(fpl: FplSource, entry: FplEntry, league: FplLeague) -> list[FplStanding]:
    """The table page the team is on, with the next page over when a near Rival is there."""
    guess = max(((league.entry_rank or 1) - 1) // STANDINGS_PAGE_SIZE + 1, 1)
    # Tied ranks and a moving table can put the team a page away from where its rank says.
    pages: dict[int, tuple[FplStanding, ...]] = {}

    async def read(number: int) -> tuple[FplStanding, ...]:
        if number not in pages:
            table = await fpl.standings(league.kind, league.id, number) if number >= 1 else None
            pages[number] = table.rows if table else ()
        return pages[number]

    for number in (guess, guess + 1, guess - 1):
        you = next((r for r in await read(number) if r.entry_id == entry.id), None)
        if you is not None:
            place = (you.position - 1) % STANDINGS_PAGE_SIZE
            if place < NEAREST:
                await read(number - 1)
            if place >= STANDINGS_PAGE_SIZE - NEAREST:
                await read(number + 1)
            return [row for page in sorted(pages) for row in pages[page]]
    raise CompanionError(f"Team {entry.id} is not in the table of {league.name} yet.")
