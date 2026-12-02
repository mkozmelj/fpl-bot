"""Whether the Scout overrides help, from the scored shadow (tickets 54 and 58): pure.

A shadow row exists only where some override moved a Footballer's Gameweek. The regex moved him
if the regex figures differ from those with no overrides, Claude if the figures with Claude's
differ from the regex ones.

The bar for switching Claude-derived overrides on (spec 43, "Shadow"): over the Claude-affected
Footballer-Gameweeks, spread over enough Gameweeks and numerous enough, the minutes error with
them is lower than with no overrides at all.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass

from fplbot.prediction.settings import CLAUDE_BAR_FOOTBALLER_GAMEWEEKS, CLAUDE_BAR_GAMEWEEKS
from fplbot.store.scout import ScoutShadowRow


@dataclass(frozen=True)
class Errors:
    """Mean absolute errors against what was played and scored; None over no rows."""

    minutes: float | None
    xp: float | None


@dataclass(frozen=True)
class Group:
    """Some Footballer-Gameweeks, predicted three ways."""

    footballer_gameweeks: int
    gameweeks: int
    none: Errors
    regex: Errors
    claude: Errors  # the regex's overrides and Claude's


@dataclass(frozen=True)
class ScoutReport:
    moved: Group  # every scored Footballer-Gameweek some override moved
    moved_by_regex: int
    claude: Group  # those Claude moved

    @property
    def claude_bar_met(self) -> bool:
        group = self.claude
        with_claude, without = group.claude.minutes, group.none.minutes
        return (
            group.gameweeks >= CLAUDE_BAR_GAMEWEEKS
            and group.footballer_gameweeks >= CLAUDE_BAR_FOOTBALLER_GAMEWEEKS
            and with_claude is not None
            and without is not None
            and with_claude < without
        )


def scout_report(rows: Sequence[ScoutShadowRow]) -> ScoutReport:
    """``rows``: a season's shadow; those not yet scored are left out."""
    scored = [r for r in rows if r.actual_minutes is not None and r.actual_points is not None]
    by_regex = [r for r in scored if _differ(r.xmins_none, r.xp_none, r.xmins_regex, r.xp_regex)]
    by_claude = [
        r for r in scored if _differ(r.xmins_regex, r.xp_regex, r.xmins_claude, r.xp_claude)
    ]
    return ScoutReport(_group(scored), len(by_regex), _group(by_claude))


def _differ(minutes: float, xp: float, other_minutes: float, other_xp: float) -> bool:
    return not (
        math.isclose(minutes, other_minutes, abs_tol=1e-4)
        and math.isclose(xp, other_xp, abs_tol=1e-4)
    )


def _group(rows: Sequence[ScoutShadowRow]) -> Group:
    return Group(
        len(rows),
        len({r.gameweek for r in rows}),
        _errors([(r.xmins_none, r.xp_none, r) for r in rows]),
        _errors([(r.xmins_regex, r.xp_regex, r) for r in rows]),
        _errors([(r.xmins_claude, r.xp_claude, r) for r in rows]),
    )


def _errors(predictions: Sequence[tuple[float, float, ScoutShadowRow]]) -> Errors:
    if not predictions:
        return Errors(None, None)
    n = len(predictions)
    return Errors(
        sum(abs(minutes - (r.actual_minutes or 0)) for minutes, _, r in predictions) / n,
        sum(abs(xp - (r.actual_points or 0)) for _, xp, r in predictions) / n,
    )
