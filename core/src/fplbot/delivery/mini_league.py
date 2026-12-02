"""The Mini-league Goal's side of ``/captain`` (ticket 52): what the pure ``advice/mini_league.py``
needs from the store, and the result ``delivery/captain.py`` renders.

In a classic Goal league: the Member's lead over the Rivals directly above and below them (from
the stored table), the weekly points difference to each (final Gameweeks only), the captains of
the Rivals ``/rivals`` compares with (nearest 2 above and 2 below) and the Squad of the Rival
above, all at the last deadline. A head-to-head table ranks by match points, so no lead is
measured: this Gameweek's opponent's captain takes the Elite's place. Without a table to read
the standing from, the caller gives the Overall rank advice and says so.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from fplbot.advice.mini_league import (
    Contest,
    MiniLeagueCaptain,
    MiniLeagueState,
    Standing,
    contest,
    mini_league_captain,
    mini_league_state,
    neighbours,
)
from fplbot.advice.rivals import goal_table, nearest_rivals
from fplbot.delivery.advice_basis import AdviceBasis
from fplbot.sources.fpl import FplStanding, LeagueKind
from fplbot.store.leagues import LeagueStore, LeagueTable
from fplbot.store.members import MemberRecord
from fplbot.store.reference import ReferenceStore
from fplbot.store.rivals import RivalHistoryStore, RivalPicksStore, TeamPicks


class NoStanding(StrEnum):
    """Why no ahead/close/behind state was worked out."""

    NOT_IN_TABLE = "not_in_table"  # no stored table, or the Member isn't in it
    ALONE = "alone"  # nobody else in the table
    HEAD_TO_HEAD = "head_to_head"


@dataclass(frozen=True)
class RivalCaptains:
    """Whom the Rivals compared with captained at the last deadline."""

    gameweek: int  # the last deadline's
    count: int  # how many of them have picks stored
    shares: Mapping[int, float] | None  # captain share by Footballer ID; None without picks


@dataclass(frozen=True)
class LeagueCaptain:
    """What the Mini-league Goal did, for the Goal risk line (and ``/why``)."""

    league: str
    no_standing: NoStanding | None
    state: MiniLeagueState | None  # None exactly when ``no_standing`` is set
    result: MiniLeagueCaptain | None  # None: the Overall rank advice is given instead
    rivals: RivalCaptains | None  # None with ``result``
    most_common: tuple[str, ...] = ()  # names of ``result.most_common``


class MiniLeagueReader:
    def __init__(
        self,
        *,
        reference: ReferenceStore,
        leagues: LeagueStore,
        picks: RivalPicksStore,
        history: RivalHistoryStore,
    ) -> None:
        self._reference = reference
        self._leagues = leagues
        self._picks = picks
        self._history = history

    async def captain(
        self, member: MemberRecord, league_name: str, basis: AdviceBasis
    ) -> LeagueCaptain:
        """The captain advice for a Member whose Goal is the Mini-league ``league_name``."""
        followed = await self._leagues.followed(member.number, basis.season)
        table = goal_table(member, followed)
        if table is None or member.team_id is None:
            return _no_standing(league_name, NoStanding.NOT_IN_TABLE)
        if table.kind == LeagueKind.H2H:
            return await self._head_to_head(member, table, basis)
        beside = neighbours(table.rows, member.team_id)
        nearest = nearest_rivals(table.rows, member.team_id)
        if beside is None or nearest is None:
            return _no_standing(table.name, NoStanding.NOT_IN_TABLE)
        left = await self._gameweeks_left(basis)
        you = next(row for row in table.rows if row.entry_id == member.team_id)
        above, below = await self._contests(basis, you, beside, left)
        state = mini_league_state(above, below, left)
        if state is None:
            return _no_standing(table.name, NoStanding.ALONE)
        picks = await self._picks.team_picks(
            basis.season, basis.last.id, [r.entry_id for r in nearest]
        )
        rivals = _captains(basis.last.id, list(picks.values()))
        leader = None if above is None else picks.get(above.entry_id)
        result = mini_league_captain(
            basis.outlooks(),
            state.standing,
            left,
            rivals.shares,
            None if leader is None else leader.squad,
        )
        return await self._found(basis, table.name, None, state, result, rivals)

    async def _head_to_head(
        self, member: MemberRecord, table: LeagueTable, basis: AdviceBasis
    ) -> LeagueCaptain:
        opponent = await self._leagues.h2h_opponent(
            member.number, basis.season, table.league_id, basis.gameweek
        )
        entries = [] if opponent is None or opponent.entry_id is None else [opponent.entry_id]
        picks = await self._picks.team_picks(basis.season, basis.last.id, entries)
        rivals = _captains(basis.last.id, list(picks.values()))
        left = await self._gameweeks_left(basis)
        result = mini_league_captain(basis.outlooks(), Standing.CLOSE, left, rivals.shares, None)
        return await self._found(basis, table.name, NoStanding.HEAD_TO_HEAD, None, result, rivals)

    async def _contests(
        self,
        basis: AdviceBasis,
        you: FplStanding,
        beside: tuple[FplStanding | None, FplStanding | None],
        gameweeks_left: int,
    ) -> tuple[Contest | None, Contest | None]:
        entries = [you.entry_id, *(r.entry_id for r in beside if r is not None)]
        weekly = await self._history.weekly_points(basis.season, entries)
        final = {g.id for g in await self._reference.gameweeks(basis.season) if g.final}
        yours = weekly.get(you.entry_id, {})

        def against(rival: FplStanding | None) -> Contest | None:
            if rival is None:
                return None
            theirs = weekly.get(rival.entry_id, {})
            common = sorted(final & yours.keys() & theirs.keys())
            differences = [yours[g] - theirs[g] for g in common]
            return contest(
                rival.entry_id,
                rival.team_name,
                you.points - rival.points,
                differences,
                gameweeks_left,
            )

        above, below = beside
        return against(above), against(below)

    async def _gameweeks_left(self, basis: AdviceBasis) -> int:
        """From the Gameweek advised on to the season's last."""
        gameweeks = await self._reference.gameweeks(basis.season)
        return sum(1 for g in gameweeks if g.id >= basis.gameweek)

    async def _found(
        self,
        basis: AdviceBasis,
        league: str,
        no_standing: NoStanding | None,
        state: MiniLeagueState | None,
        result: MiniLeagueCaptain,
        rivals: RivalCaptains,
    ) -> LeagueCaptain:
        names = await self._reference.footballer_names(basis.season, result.most_common)
        most_common = tuple(names[f] for f in result.most_common if f in names)
        return LeagueCaptain(league, no_standing, state, result, rivals, most_common)


def _no_standing(league: str, why: NoStanding) -> LeagueCaptain:
    return LeagueCaptain(league, why, None, None, None)


def _captains(gameweek: int, picks: Sequence[TeamPicks]) -> RivalCaptains:
    if not picks:
        return RivalCaptains(gameweek, 0, None)
    captains = [p.captain for p in picks if p.captain is not None]
    shares = {f: captains.count(f) / len(picks) for f in set(captains)}
    return RivalCaptains(gameweek, len(picks), shares)
