"""Advice commands: ``/squad``, ``/league``, ``/rivals``, ``/gap``, ``/captain``, ``/bench``,
``/why`` and ``/note``. They are paused while a new season waits for the owner's ``/rollover``
(``flow.py``)."""

from zoneinfo import ZoneInfo

from fplbot.advice.league_table import league_view
from fplbot.advice.rivals import goal_table, opponent_gameweek
from fplbot.clock import UK_ZONE, Clock
from fplbot.delivery import texts
from fplbot.delivery.bench import Bench
from fplbot.delivery.captain import Captain
from fplbot.delivery.elite import EliteGaps
from fplbot.delivery.member_flow.turn import Handlers, Turn
from fplbot.delivery.notes import Notes
from fplbot.delivery.rivals import RivalGaps
from fplbot.delivery.why import Why
from fplbot.sources.fpl import FplSource, LeagueKind
from fplbot.store.leagues import LeagueStore, LeagueTable
from fplbot.store.reference import Deadlines, ReferenceStore
from fplbot.store.seasons import season_of
from fplbot.store.squads import Squad, SquadPick, SquadStore


class AdviceViews:
    def __init__(
        self,
        *,
        fpl: FplSource,
        clock: Clock,
        reference: ReferenceStore,
        squads: SquadStore,
        leagues: LeagueStore,
        rival_gaps: RivalGaps,
        elite_gaps: EliteGaps,
        captain: Captain,
        bench: Bench,
        why: Why,
        notes: Notes,
    ) -> None:
        self._fpl = fpl
        self._clock = clock
        self._reference = reference
        self._squads = squads
        self._leagues = leagues
        self._rival_gaps = rival_gaps
        self._elite_gaps = elite_gaps
        self._captain_advice = captain
        self._bench_advice = bench
        self._why_advice = why
        self._notes = notes

    def handlers(self) -> Handlers:
        return Handlers(
            commands={
                "/squad": self._squad,
                "/league": self._league,
                "/rivals": self._rivals,
                "/gap": self._gap,
                "/captain": self._captain,
                "/bench": self._bench,
                "/why": self._why,
                "/note": self._note,
            }
        )

    async def _squad(self, turn: Turn, argument: str) -> None:
        await self._reference.ensure_loaded(self._fpl)
        now = self._clock.now()
        deadlines = await self._reference.deadlines(now)
        last = deadlines.last
        if last is None:
            turn.say(texts.NO_DEADLINE_YET if deadlines.next else texts.FPL_UNREACHABLE)
            return
        hidden = _picks_hidden_note(deadlines, turn.member.timezone)
        squad = await self._squads.squad(turn.member.number, season_of(now), last.id)
        if squad is None:
            turn.say(texts.no_squad(last.id, hidden))
            return
        turn.say(_squad_text(turn.member.team_name or "", squad, hidden))

    async def _league(self, turn: Turn, argument: str) -> None:
        member = turn.member
        season = season_of(self._clock.now())
        table = goal_table(member, await self._leagues.followed(member.number, season))
        if table is None or member.team_id is None:
            turn.say(texts.LEAGUE_NONE)
            return
        lines = [_league_text(table, member.team_id)]
        deadlines = await self._reference.deadlines(self._clock.now())
        current = opponent_gameweek(deadlines)
        if table.kind == LeagueKind.H2H and current is not None:
            gameweek = current.id
            opponent = await self._leagues.h2h_opponent(
                member.number, season, table.league_id, gameweek
            )
            if opponent is not None:
                lines.append(texts.league_h2h_opponent(gameweek, opponent.team_name))
        turn.say("\n".join(lines))

    async def _rivals(self, turn: Turn, argument: str) -> None:
        turn.say(await self._rival_gaps.reply(turn.member, argument))

    async def _gap(self, turn: Turn, argument: str) -> None:
        turn.say(await self._elite_gaps.reply(turn.member, argument))

    async def _captain(self, turn: Turn, argument: str) -> None:
        turn.say(await self._captain_advice.reply(turn.member))

    async def _bench(self, turn: Turn, argument: str) -> None:
        turn.say(await self._bench_advice.reply(turn.member))

    async def _why(self, turn: Turn, argument: str) -> None:
        turn.say(await self._why_advice.reply(turn.member, argument))

    async def _note(self, turn: Turn, argument: str) -> None:
        turn.say(await self._notes.reply(turn.member, argument))


def _league_text(table: LeagueTable, team_id: int) -> str:
    view = league_view(table.rows, team_id)
    rows: list[str] = []
    for row in view.rows:
        if row.after_gap:
            rows.append(texts.LEAGUE_SKIPPED_ROWS)
        rows.append(texts.league_row(row.rank, row.movement, row.team_name, row.points, row.you))
    notes: list[str] = []
    if not table.complete:
        notes.append(texts.LEAGUE_BIG)
    if not view.you_in_table:
        notes.append(texts.LEAGUE_NOT_IN_TABLE)
    else:
        if view.behind:
            notes.append(texts.league_behind(view.behind.points, view.behind.team_name))
        if view.ahead:
            notes.append(texts.league_ahead(view.ahead.points, view.ahead.team_name))
        leader = view.leader_gap
        notes.append(texts.LEAGUE_LEADER_YOU if leader is None else texts.league_leader(leader))
    header = texts.league_header(table.name, table.gameweek, table.gameweek_finished)
    return "\n".join([header, *rows, "", *notes])


_POSITION_ORDER = ("GKP", "DEF", "MID", "FWD")


def _squad_text(team_name: str, squad: Squad, hidden_note: str | None) -> str:
    # "?": a Footballer missing from reference data (e.g. added after the last refresh).
    lines = [
        (position, [_pick_label(p) for p in squad.xi if (p.position or "?") == position])
        for position in (*_POSITION_ORDER, "?")
    ]
    return texts.squad(
        team_name,
        squad.gameweek,
        [(position, names) for position, names in lines if names],
        [_pick_label(p) for p in squad.bench],
        hidden_note,
    )


def _pick_label(pick: SquadPick) -> str:
    if pick.is_captain:
        return texts.captain(pick.name)
    if pick.is_vice_captain:
        return texts.vice_captain(pick.name)
    return pick.name


def _picks_hidden_note(deadlines: Deadlines, timezone: str | None) -> str | None:
    """Between deadlines: which Gameweek's picks FPL still hides, and until when."""
    if deadlines.next is None or deadlines.last is None:
        return None
    zone = ZoneInfo(timezone) if timezone else UK_ZONE
    local = deadlines.next.deadline.astimezone(zone).strftime("%a %d %b %H:%M")
    return texts.picks_hidden(deadlines.next.id, local, deadlines.last.id)
