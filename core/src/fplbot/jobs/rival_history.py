"""Fetching Rival history (ticket 52) for the Mini-league captain.

For each Member whose Goal is a classic Mini-league, the Rivals directly above and below them in
that league's stored table: their ``entry/{id}/history/``, read when the latest final Gameweek
isn't stored for them yet. The Followed-league recompute calls it, so it runs after each
Gameweek is final (``gw_final``) and when a Member joins or switches Goal. Only final Gameweeks
are stored. A head-to-head table ranks by match points, so no lead is measured there. With
nothing missing it makes no request.
"""

import logging

from fplbot.advice.mini_league import neighbours
from fplbot.advice.rivals import goal_table
from fplbot.sources.fpl import FplSource, LeagueKind
from fplbot.store.leagues import LeagueStore
from fplbot.store.members import Goal, MemberStore
from fplbot.store.reference import ReferenceStore
from fplbot.store.rivals import RivalHistoryStore

log = logging.getLogger(__name__)


class RivalHistory:
    def __init__(
        self,
        *,
        members: MemberStore,
        leagues: LeagueStore,
        reference: ReferenceStore,
        store: RivalHistoryStore,
    ) -> None:
        self._members = members
        self._leagues = leagues
        self._reference = reference
        self._store = store

    async def fetch_missing(self, fpl: FplSource, season: str) -> None:
        """Raises ``FplError``; histories read before a failure stay stored."""
        final = {g.id for g in await self._reference.gameweeks(season) if g.final}
        if not final:
            return
        missing = await self._store.missing(season, max(final), await self._rivals(season))
        stored = 0
        for entry in missing:
            history = await fpl.history(entry)
            if history is None:
                continue  # no such team any more: sigma falls back to the prior
            points = {
                g.gameweek: g.points - g.transfers_cost
                for g in history.gameweeks
                if g.gameweek in final
            }
            await self._store.save(season, entry, points)
            stored += 1
        if missing:
            log.info("rival history stored for %d rivals", stored)

    async def _rivals(self, season: str) -> list[int]:
        """The team IDs above and below each Mini-league Member in their Goal league."""
        rivals: set[int] = set()
        for member in await self._members.with_teams():
            if member.goal is not Goal.LEAGUE or member.team_id is None:
                continue
            table = goal_table(member, await self._leagues.followed(member.number, season))
            if table is None or table.kind != LeagueKind.CLASSIC:
                continue
            beside = neighbours(table.rows, member.team_id)
            rivals.update(row.entry_id for row in beside or () if row is not None)
        return sorted(rivals)
