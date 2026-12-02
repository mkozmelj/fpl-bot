"""``/captain`` (ticket 51): captain and vice-captain for the next Gameweek, on demand only.

``advise`` gathers the shared basis (``advice_basis.py``) and, by the Member's Goal, either the
Elite captain shares and the pure ``advice/captain.py`` (Overall rank) or the Mini-league
standing and captain (``mini_league.py``, ticket 52); ``render`` is the fixed template (no
Claude call). The Goal changes the captain only.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from fplbot.advice.captain import CaptainAdvice, TieBreak, captain_advice, elite_cohort
from fplbot.advice.mini_league import GoalCall
from fplbot.delivery import texts
from fplbot.delivery.advice_basis import AdviceBasis, AdviceBasisReader
from fplbot.delivery.gap_lines import percent
from fplbot.delivery.mini_league import LeagueCaptain, MiniLeagueReader, NoStanding
from fplbot.prediction.settings import DEFAULT_ADVICE_SETTINGS
from fplbot.store.elite import EliteStore
from fplbot.store.members import Goal, MemberRecord
from fplbot.store.squads import SquadStore


@dataclass(frozen=True)
class EliteCaptains:
    """The Elite captain shares that may break a tie: those of the last deadline's sample."""

    cohort: str
    gameweek: int  # the last deadline's
    shares: Mapping[int, float] | None  # None: no figures for that Gameweek
    stale_gameweek: int | None = None  # without them: older figures, left unused


@dataclass(frozen=True)
class CaptainView:
    basis: AdviceBasis
    advice: CaptainAdvice
    # The Elite shares behind ``advice``; None when the Mini-league Goal decided it.
    elite: EliteCaptains | None
    # Set when the Member's Goal is Mini-league.
    league: LeagueCaptain | None = None


class Captain:
    def __init__(
        self,
        *,
        basis: AdviceBasisReader,
        squads: SquadStore,
        elite: EliteStore,
        mini_league: MiniLeagueReader,
    ) -> None:
        self._basis = basis
        self._squads = squads
        self._elite = elite
        self._mini_league = mini_league

    async def reply(self, member: MemberRecord) -> str:
        view = await self.advise(member)
        return view if isinstance(view, str) else render(view)

    async def advise(self, member: MemberRecord) -> CaptainView | str:
        """The advice and what it rests on, or the reply to send when there is none."""
        basis = await self._basis.read(member)
        if isinstance(basis, str):
            return basis
        league = None
        if member.goal is Goal.LEAGUE and member.league is not None:
            league = await self._mini_league.captain(member, member.league.name, basis)
            if league.result is not None:
                return CaptainView(basis, league.result.advice, None, league)
        rank = await self._squads.overall_rank(member.number, basis.season)
        elite = await self._elite_captains(basis.season, elite_cohort(rank), basis.last.id)
        advice = captain_advice(basis.outlooks(), elite.shares)
        return CaptainView(basis, advice, elite, league)

    async def _elite_captains(self, season: str, cohort: str, gameweek: int) -> EliteCaptains:
        figures = await self._elite.figures(season, gameweek, cohort)
        if figures is not None:
            shares = {f: s.captain for f, s in figures.footballers.items()}
            return EliteCaptains(cohort, gameweek, shares)
        older = await self._elite.figures(season, gameweek - 1, cohort)
        return EliteCaptains(cohort, gameweek, None, None if older is None else older.gameweek)


def render(view: CaptainView) -> str:
    advice, names = view.advice, view.basis.names()
    lines = [*view.basis.header(texts.CAPTAIN_TITLE), ""]
    lines += [
        texts.captain_option(place, names[option.footballer_id], option.xp, captain=place == 1)
        for place, option in enumerate(advice.options, start=1)
    ]
    lines += _reason(view, names)
    lines.append("")
    vice = advice.vice
    floor = percent(DEFAULT_ADVICE_SETTINGS.vice_start_probability_floor)
    if vice is None:
        lines.append(texts.captain_no_vice(floor))
    else:
        lines.append(texts.captain_vice(names[vice.footballer_id], vice.xp))
        lines.append(texts.captain_vice_reason(floor, percent(vice.start_probability)))
    return "\n".join(lines)


def _reason(view: CaptainView, names: dict[int, str]) -> list[str]:
    """Why this captain, tagged Evidence (xP), Practice (Elite or Rival share) or Goal risk."""
    advice, league = view.advice, view.league
    result = None if league is None else league.result
    if result is not None and result.top_xp is not None:  # a variance choice
        top = result.top_xp
        lines = [
            texts.captain_passed_over(
                names[advice.captain.footballer_id],
                advice.captain.xp,
                names[top.footballer_id],
                top.xp,
            )
        ]
    elif advice.tie_break is None:
        runner_up = advice.options[1]
        lines = [
            texts.captain_clear(
                names[advice.captain.footballer_id],
                advice.captain.xp - runner_up.xp,
                names[runner_up.footballer_id],
            )
        ]
    else:
        tied = [names[c.footballer_id] for c in advice.tied]
        lines = [texts.captain_too_close(tied, DEFAULT_ADVICE_SETTINGS.tie_band)]
        lines.append(_tie_break(view, names))
    if league is not None:
        lines.append(_goal_risk(view, league, names))
    return lines


def _tie_break(view: CaptainView, names: dict[int, str]) -> str:
    advice, elite = view.advice, view.elite

    def of(shares: Mapping[int, float]) -> list[tuple[str, int]]:
        return [
            (names[c.footballer_id], percent(shares.get(c.footballer_id, 0.0))) for c in advice.tied
        ]

    level = advice.tie_break == TieBreak.LEVEL_SHARES
    if elite is not None:
        if advice.tie_break == TieBreak.NO_SHARES or elite.shares is None:
            return texts.captain_no_elite(elite.cohort, elite.gameweek, elite.stale_gameweek)
        template = texts.captain_level_shares if level else texts.captain_elite_share
        return template(elite.cohort, elite.gameweek, of(elite.shares))
    rivals = None if view.league is None else view.league.rivals
    if advice.tie_break != TieBreak.NO_SHARES and rivals and rivals.shares is not None:
        template = texts.captain_level_rival_shares if level else texts.captain_rival_share
        return template(rivals.count, rivals.gameweek, of(rivals.shares))
    # Behind in a Mini-league the Rivals' captains don't break ties; otherwise there are none.
    unknown = rivals is not None and rivals.shares is None
    return texts.captain_tie_by_xp(rivals.gameweek if unknown and rivals else None)


def _goal_risk(view: CaptainView, league: LeagueCaptain, names: dict[int, str]) -> str:
    result, rivals, state = league.result, league.rivals, league.state
    if league.no_standing == NoStanding.HEAD_TO_HEAD and result and rivals:
        return texts.goal_risk_head_to_head(
            league.league,
            view.basis.gameweek,
            rivals.gameweek,
            known=result.call == GoalCall.RIVAL_SHARES,
        )
    if result is None or rivals is None or state is None:
        return texts.goal_risk_no_standing(
            league.league, alone=league.no_standing == NoStanding.ALONE
        )
    contests = [(c.lead, c.team_name) for c in (state.above, state.below) if c is not None]
    where = texts.goal_risk_where(league.league, contests, state.gameweeks_left)
    pick = names[view.advice.captain.footballer_id]
    leader = "" if state.above is None else state.above.team_name
    allowance = percent(DEFAULT_ADVICE_SETTINGS.differential_allowance)
    match result.call:
        case GoalCall.MATCH:
            return texts.goal_risk_match(where, pick)
        case GoalCall.NO_MATCH:
            owned = any(f in names for f in result.most_common)
            band = DEFAULT_ADVICE_SETTINGS.tie_band
            return texts.goal_risk_no_match(where, league.most_common, band if owned else None)
        case GoalCall.RIVAL_SHARES:
            return texts.goal_risk_close(where)
        case GoalCall.NO_RIVAL_SHARES:
            return texts.goal_risk_no_rival_captains(state.standing, where, rivals.gameweek)
        case GoalCall.DIFFERENTIAL:
            return texts.goal_risk_differential(where, pick, leader, allowance)
        case GoalCall.LACKED_TOP:
            return texts.goal_risk_lacked_top(where, pick, leader)
        case GoalCall.NO_DIFFERENTIAL:
            return texts.goal_risk_no_differential(where, leader, allowance)
        case GoalCall.NO_RIVAL_SQUAD:
            return texts.goal_risk_no_rival_squad(where, leader, rivals.gameweek)
        case GoalCall.TOO_EARLY:
            limit = DEFAULT_ADVICE_SETTINGS.differential_gameweeks
            return texts.goal_risk_too_early(where, limit)
        case GoalCall.HOPELESS:
            return texts.goal_risk_hopeless(league.league, contests, state.gameweeks_left)
