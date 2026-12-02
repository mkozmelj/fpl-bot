"""What ``/why`` sends Claude about each kind of advice (ticket 55): the structured result, with
every figure rounded as the template shows it (the numbers guard compares with these).

**Privacy** (spec 43): only Footballer names, numbers and tags. Never a Member identifier, a
team ID or chat ID, a team name or a league name: Rivals are "the Rival above" and "the Rival
below". Build new fields from figures and Footballers, never from a Member or Rival record.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from fplbot.advice.captain import TieBreak
from fplbot.advice.gap import GapLine
from fplbot.advice.mini_league import GoalCall
from fplbot.advice.outlook import Outlook
from fplbot.delivery import texts
from fplbot.delivery.advice_basis import AdviceBasis
from fplbot.delivery.bench import BenchView
from fplbot.delivery.captain import CaptainView
from fplbot.delivery.elite import GapView
from fplbot.delivery.gap_lines import name, percent, signed
from fplbot.delivery.mini_league import LeagueCaptain, NoStanding
from fplbot.prediction.settings import DEFAULT_ADVICE_SETTINGS

EVIDENCE = "Evidence"
PRACTICE = "Practice"
GOAL_RISK = "Goal risk"

_GOAL_CALLS: dict[GoalCall, str] = {
    GoalCall.MATCH: ("ahead of the Rivals, so the captain matches the captain most of them picked"),
    GoalCall.NO_MATCH: (
        "ahead of the Rivals, but their most common captain is not in the Squad or not close "
        "enough in xP, so no xP is given up to match them"
    ),
    GoalCall.RIVAL_SHARES: (
        "a close contest, so the usual rules apply with the Rivals' captains in place of the "
        "Elite's"
    ),
    GoalCall.NO_RIVAL_SHARES: "the Rivals' captains are not known, so xP decides",
    GoalCall.DIFFERENTIAL: (
        "behind, so the captain is a variance choice that the Rival above does not have, giving "
        "up some expected points for a way to catch up"
    ),
    GoalCall.LACKED_TOP: (
        "behind, and the Rival above does not have the captain, who also has the highest xP"
    ),
    GoalCall.NO_DIFFERENTIAL: (
        "behind, but no captain the Rival above lacks is close enough in xP, so the top-xP pick "
        "stands"
    ),
    GoalCall.NO_RIVAL_SQUAD: (
        "behind, but the Squad of the Rival above is not known, so the top-xP pick stands"
    ),
    GoalCall.TOO_EARLY: (
        "behind, but with this many Gameweeks left it is early for a variance choice, so the "
        "top-xP pick stands"
    ),
    GoalCall.HOPELESS: (
        "too far behind to catch up, so the top-xP pick stands; switching the Goal to Overall "
        "rank is worth considering"
    ),
}


@dataclass(frozen=True)
class WhyData:
    data: dict[str, Any]
    names: frozenset[str]  # every Footballer ``data`` names


def captain_data(view: CaptainView) -> WhyData:
    advice, names = view.advice, view.basis.names()

    def option(footballer: Outlook) -> dict[str, Any]:
        return {"name": names[footballer.footballer_id], "xp": _xp(footballer.xp)}

    reasons = _captain_reasons(view, names)
    mentioned = {names[o.footballer_id] for o in (*advice.options, *advice.tied)}
    league = view.league
    if league is not None:
        reasons.append(_goal_risk(league))
        mentioned.update(league.most_common)
        if league.result is not None and league.result.top_xp is not None:
            mentioned.add(names[league.result.top_xp.footballer_id])
    vice = advice.vice
    vice_data: dict[str, Any] | str = "no starter in another match is likely enough to start"
    if vice is not None:
        mentioned.add(names[vice.footballer_id])
        vice_data = option(vice) | {
            "tag": EVIDENCE,
            "why": "highest xP among the recommended XI in a different match, likely to start",
            "chance_to_start_percent": percent(vice.start_probability),
            "minimum_chance_to_start_percent": percent(
                DEFAULT_ADVICE_SETTINGS.vice_start_probability_floor
            ),
        }
    data = _basis("captain", view.basis) | {
        "captain": names[advice.captain.footballer_id],
        "best_options_pick_first": [option(o) for o in advice.options],
        "reasons": reasons,
        "vice_captain": vice_data,
    }
    return WhyData(data, frozenset(mentioned))


def _captain_reasons(view: CaptainView, names: Mapping[int, str]) -> list[dict[str, Any]]:
    advice, league = view.advice, view.league
    result = None if league is None else league.result
    if result is not None and result.top_xp is not None:  # a variance choice
        top = result.top_xp
        return [
            {
                "tag": EVIDENCE,
                "the_captain_is_not_the_highest_xp": True,
                "highest_xp": {"name": names[top.footballer_id], "xp": _xp(top.xp)},
            }
        ]
    if advice.tie_break is None:
        runner_up = advice.options[1]
        return [
            {
                "tag": EVIDENCE,
                "clear_highest_xp": True,
                "xp_ahead_of_next": _xp(advice.captain.xp - runner_up.xp),
                "next": names[runner_up.footballer_id],
            }
        ]
    too_close = {
        "tag": EVIDENCE,
        "too_close_to_call": [names[o.footballer_id] for o in advice.tied],
        "within_xp": DEFAULT_ADVICE_SETTINGS.tie_band,
    }
    return [too_close, _tie_break(view, names)]


def _tie_break(view: CaptainView, names: Mapping[int, str]) -> dict[str, Any]:
    advice, elite = view.advice, view.elite
    if elite is not None:
        whose, gameweek, shares = f"Elite (top {elite.cohort})", elite.gameweek, elite.shares
    else:
        rivals = None if view.league is None else view.league.rivals
        whose, gameweek, shares = (
            ("Rivals", None, None) if rivals is None else ("Rivals", rivals.gameweek, rivals.shares)
        )
    if advice.tie_break == TieBreak.NO_SHARES or shares is None:
        return {"tag": EVIDENCE, "tie_broken_by": "the higher xP: no captain shares to use"}
    decided = advice.tie_break == TieBreak.SHARE
    return {
        "tag": PRACTICE if decided else EVIDENCE,
        "tie_broken_by": f"{whose} captain share"
        if decided
        else f"the higher xP: {whose} captain shares do not separate them",
        "shares_from_gameweek": gameweek,
        "captain_shares": [
            {"name": names[o.footballer_id], "percent": percent(shares.get(o.footballer_id, 0.0))}
            for o in advice.tied
        ],
    }


def _goal_risk(league: LeagueCaptain) -> dict[str, Any]:
    reason: dict[str, Any] = {"tag": GOAL_RISK, "goal": "stay ahead of the Rivals in a Mini-league"}
    result, state = league.result, league.state
    if result is None:
        reason["outcome"] = (
            "the standing against Rivals is unknown: this is the Overall rank advice"
        )
        return reason
    if league.no_standing == NoStanding.HEAD_TO_HEAD:
        reason["outcome"] = (
            "a head-to-head league, so no points lead is measured: the opponent's captain takes "
            "the Elite's place"
            if result.call == GoalCall.RIVAL_SHARES
            else "a head-to-head league and the opponent's captain is not known, so xP decides"
        )
        return reason
    reason["outcome"] = _GOAL_CALLS[result.call]
    if league.most_common:
        reason["rivals_most_common_captain"] = list(league.most_common)
    if result.call in (GoalCall.DIFFERENTIAL, GoalCall.NO_DIFFERENTIAL):
        allowance = percent(DEFAULT_ADVICE_SETTINGS.differential_allowance)
        reason["close_enough_means_within_percent_of_highest_xp"] = allowance
    if result.call == GoalCall.TOO_EARLY:
        limit = DEFAULT_ADVICE_SETTINGS.differential_gameweeks
        reason["variance_choices_start_with_gameweeks_left"] = limit
    if state is not None:
        reason["standing"] = state.standing.value
        reason["gameweeks_left"] = state.gameweeks_left
        for side, contest in (("above", state.above), ("below", state.below)):
            if contest is not None:
                how = "ahead of" if contest.lead > 0 else "behind"
                reason[f"against_the_rival_{side}"] = (
                    "level on points"
                    if contest.lead == 0
                    else f"{abs(contest.lead)} points {how} him"
                )
    return reason


def bench_data(view: BenchView) -> WhyData:
    advice, names = view.advice, view.basis.names()

    def starts(footballers: Iterable[Outlook]) -> list[dict[str, Any]]:
        return [
            {
                "name": names[f.footballer_id],
                "chance_to_start_percent": percent(f.start_probability),
            }
            for f in footballers
        ]

    subs: list[dict[str, Any]] = []
    for sub in (advice.sub_goalkeeper, *advice.subs):
        entry: dict[str, Any] = {"name": names[sub.outlook.footballer_id]}
        if sub.p_needed is None:  # Bench Boost
            entry["xp"] = _xp(sub.outlook.xp)
        else:
            entry["xp_if_he_plays"] = _xp(sub.xp_if_plays)
            entry["p_needed_percent"] = percent(sub.p_needed)
        subs.append(entry)
    data = _basis("bench", view.basis) | {
        "formation": "-".join(map(str, advice.formation)),
        "xi_xp": _xp(advice.xi_xp),
        "xi": [
            {"name": names[f.footballer_id], "position": f.position, "xp": _xp(f.xp)}
            for f in advice.xi
        ],
        "sub_goalkeeper": subs[0],
        "outfield_subs_in_order": subs[1:],
        "reasons": [
            {"tag": EVIDENCE, "xi": "no legal formation of the Squad has more xP"},
            {
                "tag": EVIDENCE,
                "bench_order": "by P(needed), the chance a place opens for him, times xP if he "
                "plays",
            },
        ],
    }
    if advice.warning is not None:
        warning: dict[str, Any] = {"tag": EVIDENCE}
        if advice.warning.uncovered:
            warning["likely_blank_with_no_legal_cover"] = starts(advice.warning.uncovered)
        if advice.warning.short:
            warning["likely_blank_not_all_coverable"] = starts(advice.warning.short)
            warning["how_many_of_those_can_be_covered"] = advice.warning.short_covered
        data["warning"] = warning
    return WhyData(data, frozenset(names.values()))


def gap_data(view: GapView) -> WhyData:
    names = view.names
    mentioned: set[str] = set()

    def line(entry: GapLine) -> dict[str, Any]:
        footballer = name(names, entry.footballer_id)
        mentioned.add(footballer)
        return {
            "name": footballer,
            "xp": _xp(entry.weight),
            "you_start_him": entry.you_start,
            "cohort_starting_him_percent": percent(entry.reference.xi),
            "you_captain_him": entry.you_captain,
            "cohort_captaining_him_percent": percent(entry.reference.captain),
            "edge_points": signed(entry.edge),
        }

    figures = view.figures
    data: dict[str, Any] = {
        "advice": "Elite gap: where the Squad's starting XI differs from the Elite's",
        "elite_cohort": f"top {view.cohort}",
        "figures_from_gameweek": figures.gameweek,
        "figures_are_older_than_the_last_deadline": figures.gameweek != view.current,
        "sample_size": figures.sample_size,
        "margin_of_error_percent": f"{figures.margin_of_error * 100:.1f}",
        "based_on_squad_of_gameweek": view.squad_gameweek,
        "xp_model": texts.model_name(view.model),
        "edge_meaning": "points a Gameweek gained (+) or given up (−) against the average "
        "manager of the cohort, weighted by next-Gameweek xP (tag: Evidence); the shares are "
        "what the cohort does (tag: Practice)",
        "you_back_they_mostly_do_not": [line(entry) for entry in view.result.you_back],
        "they_back_you_do_not": [line(entry) for entry in view.result.they_back],
    }
    if view.result.empty:
        data["note"] = "no difference is larger than the margin of error"
    return WhyData(data, frozenset(mentioned))


def _basis(advice: str, basis: AdviceBasis) -> dict[str, Any]:
    data: dict[str, Any] = {
        "advice": advice,
        "gameweek": basis.gameweek,
        "based_on_squad_of_gameweek": basis.squad.gameweek,
        "xp_model": texts.model_name(basis.xp.model),
    }
    if basis.free_hit is not None:
        data["free_hit_played_in_gameweek"] = basis.free_hit
    return data


def _xp(value: float) -> float:
    """As the templates show it: one decimal."""
    return float(f"{value:.1f}")
