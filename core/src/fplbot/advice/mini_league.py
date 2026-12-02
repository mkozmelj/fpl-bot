"""The Mini-league Goal's captain (spec 43, "Captain and bench"; ticket 52): pure.

**Standing.** Against the nearest Rival above and the nearest below in the Goal league,
z = L / (sigma * sqrt(n)): L is the Member's lead in the table (negative when behind), n the
Gameweeks left and sigma the standard deviation of the weekly points difference, shrunk toward a
prior while few Gameweeks exist. The nearer contest (the smaller |z|; level: the Rival above)
decides: ahead, close or behind, and hopeless when far behind with few Gameweeks left.

**Captain.** Ahead and close: the Overall rank rules with the Rivals' captain share in place of
the Elite's, which within the tie band picks their most common captain. Behind with few
Gameweeks left: a captain the Rival above doesn't have, if within the differential allowance of
the top xP (a variance choice); otherwise, and when hopeless, the top xP.

The Goal changes the captain only: the vice-captain follows the usual xP rule for whoever is
captain.
"""

from collections.abc import Mapping, Sequence, Set
from dataclasses import dataclass, replace
from enum import StrEnum
from math import sqrt
from statistics import variance

from fplbot.advice.captain import ROUNDING, TOP_OPTIONS, CaptainAdvice, captain_advice, vice_captain
from fplbot.advice.outlook import Chip, Outlook
from fplbot.prediction.settings import DEFAULT_ADVICE_SETTINGS, AdviceSettings
from fplbot.sources.fpl import FplStanding

# Points: sigma never goes below this, so a Rival with identical weeks doesn't divide by zero.
_SIGMA_FLOOR = 1.0


class Standing(StrEnum):
    AHEAD = "ahead"
    CLOSE = "close"
    BEHIND = "behind"
    HOPELESS = "hopeless"


@dataclass(frozen=True)
class Contest:
    """The Member against one of the two nearest Rivals."""

    entry_id: int
    team_name: str
    lead: int  # points in the league table; negative when the Rival is ahead
    sigma: float
    z: float


@dataclass(frozen=True)
class MiniLeagueState:
    standing: Standing
    gameweeks_left: int
    above: Contest | None  # None when the Member leads the table
    below: Contest | None  # None when the Member is last


class GoalCall(StrEnum):
    """What the Mini-league Goal did to the captain pick."""

    MATCH = "match"  # ahead: the pick is the Rivals' most common captain
    NO_MATCH = "no_match"  # ahead: their most common captain is outside the tie band
    RIVAL_SHARES = "rival_shares"  # close: the usual rules, with Rival captain shares
    NO_RIVAL_SHARES = "no_rival_shares"  # ahead or close, but no Rival captains are known
    DIFFERENTIAL = "differential"  # behind: a variance choice the Rival above doesn't have
    LACKED_TOP = "lacked_top"  # behind: the top-xP captain is one the Rival above doesn't have
    NO_DIFFERENTIAL = "no_differential"  # behind: nobody they lack is close enough in xP
    NO_RIVAL_SQUAD = "no_rival_squad"  # behind, but the Rival above's Squad isn't known
    TOO_EARLY = "too_early"  # behind with too many Gameweeks left for a differential
    HOPELESS = "hopeless"


@dataclass(frozen=True)
class MiniLeagueCaptain:
    advice: CaptainAdvice
    call: GoalCall
    # The Rivals' most common captain(s), by Footballer ID (maybe not in the Member's Squad).
    most_common: tuple[int, ...] = ()
    top_xp: Outlook | None = None  # DIFFERENTIAL: the top-xP captain passed over


def neighbours(
    rows: Sequence[FplStanding], your_entry: int
) -> tuple[FplStanding | None, FplStanding | None] | None:
    """The rows directly above and below yours in the table (FPL's order); ``None`` when you are
    not in it."""
    ordered = sorted(rows, key=lambda row: row.position)
    index = next((i for i, row in enumerate(ordered) if row.entry_id == your_entry), None)
    if index is None:
        return None
    above = ordered[index - 1] if index > 0 else None
    below = ordered[index + 1] if index + 1 < len(ordered) else None
    return above, below


def sigma(differences: Sequence[int], settings: AdviceSettings = DEFAULT_ADVICE_SETTINGS) -> float:
    """The spread of the weekly points ``differences`` against one Rival. With fewer than
    ``sigma_full_gameweeks`` of them, the empirical variance is blended with the prior's in
    proportion to the Gameweeks there are (with fewer than 2, the prior alone)."""
    count = len(differences)
    if count < 2:
        return settings.sigma_prior
    weight = min(1.0, count / settings.sigma_full_gameweeks)
    blended = weight * variance(differences) + (1 - weight) * settings.sigma_prior**2
    return max(_SIGMA_FLOOR, sqrt(blended))


def contest(
    entry_id: int,
    team_name: str,
    lead: int,
    differences: Sequence[int],
    gameweeks_left: int,
    settings: AdviceSettings = DEFAULT_ADVICE_SETTINGS,
) -> Contest:
    spread = sigma(differences, settings)
    return Contest(entry_id, team_name, lead, spread, lead / (spread * sqrt(gameweeks_left)))


def mini_league_state(
    above: Contest | None,
    below: Contest | None,
    gameweeks_left: int,
    settings: AdviceSettings = DEFAULT_ADVICE_SETTINGS,
) -> MiniLeagueState | None:
    """``None`` with no Rival on either side."""
    contests = [c for c in (above, below) if c is not None]
    if not contests:
        return None
    z = min(contests, key=lambda c: abs(c.z)).z
    if z <= settings.hopeless_z and gameweeks_left <= settings.hopeless_gameweeks:
        standing = Standing.HOPELESS
    elif z <= settings.behind_z:
        standing = Standing.BEHIND
    elif z >= settings.ahead_z:
        standing = Standing.AHEAD
    else:
        standing = Standing.CLOSE
    return MiniLeagueState(standing, gameweeks_left, above, below)


def mini_league_captain(
    candidates: Sequence[Outlook],
    standing: Standing,
    gameweeks_left: int,
    rival_shares: Mapping[int, float] | None,
    leader_squad: Set[int] | None,
    settings: AdviceSettings = DEFAULT_ADVICE_SETTINGS,
    chip: Chip = Chip.NONE,
) -> MiniLeagueCaptain:
    """``rival_shares``: the captain share among the Rivals by Footballer ID, or ``None`` if no
    Rival captains are known. ``leader_squad``: the Footballers of the Rival above, or ``None``
    if unknown."""
    most_common = _most_common(rival_shares)
    if standing in (Standing.AHEAD, Standing.CLOSE):
        advice = captain_advice(candidates, rival_shares, settings, chip)
        if not most_common:
            call = GoalCall.NO_RIVAL_SHARES
        elif standing == Standing.CLOSE:
            call = GoalCall.RIVAL_SHARES
        elif advice.captain.footballer_id in most_common:
            call = GoalCall.MATCH
        else:
            call = GoalCall.NO_MATCH
        return MiniLeagueCaptain(advice, call, most_common)

    # Behind or hopeless: copying the Rivals can't close the gap, so ties go to xP.
    advice = captain_advice(candidates, None, settings, chip)
    if standing == Standing.HOPELESS:
        return MiniLeagueCaptain(advice, GoalCall.HOPELESS, most_common)
    if gameweeks_left > settings.differential_gameweeks:
        return MiniLeagueCaptain(advice, GoalCall.TOO_EARLY, most_common)
    if leader_squad is None:
        return MiniLeagueCaptain(advice, GoalCall.NO_RIVAL_SQUAD, most_common)
    top = advice.captain
    lacked = [c for c in candidates if c.footballer_id not in leader_squad and c.xp > 0]
    best = min(lacked, key=lambda c: (-c.xp, c.footballer_id), default=None)
    if best is None or best.xp < (1 - settings.differential_allowance) * top.xp - ROUNDING:
        return MiniLeagueCaptain(advice, GoalCall.NO_DIFFERENTIAL, most_common)
    if best.xp >= top.xp - ROUNDING:
        advice = _with_captain(advice, candidates, best, settings)
        return MiniLeagueCaptain(advice, GoalCall.LACKED_TOP, most_common)
    advice = _with_captain(advice, candidates, best, settings)
    return MiniLeagueCaptain(advice, GoalCall.DIFFERENTIAL, most_common, top_xp=top)


def _most_common(shares: Mapping[int, float] | None) -> tuple[int, ...]:
    if not shares:
        return ()
    highest = max(shares.values())
    return tuple(sorted(f for f, share in shares.items() if share == highest and share > 0))


def _with_captain(
    advice: CaptainAdvice,
    candidates: Sequence[Outlook],
    captain: Outlook,
    settings: AdviceSettings,
) -> CaptainAdvice:
    """``advice`` with ``captain`` as the pick, ahead of the best of the others by xP."""
    if captain == advice.captain:
        return advice
    others = sorted((c for c in candidates if c != captain), key=lambda c: (-c.xp, c.footballer_id))
    return replace(
        advice,
        options=(captain, *others[: TOP_OPTIONS - 1]),
        tied=(),
        tie_break=None,
        vice=vice_captain(candidates, captain, settings),
    )
