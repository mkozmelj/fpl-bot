"""Every tunable of the xP model, the Baseline, team strength and the captain and bench advice,
in one place (spec 43, story 7). The backtest (ticket 48) tunes these on 2024/25; change them
here, never in the logic.

Rates are per 90 minutes. A "pseudo-90s" strength is how many full matches of evidence the prior
is worth: a Footballer with that many 90s of his own data sits halfway between his own rate and
the prior.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field

from fplbot.prediction.scoring import Position
from fplbot.prediction.xp_table import ModelName

# The model advice uses (spec 43, "Core or Baseline"). Both are always computed and stored. "core"
# since 1 January 2027, when it passed the corrected backtest (evidence moderate: "Results so far"
# in docs/runbook-secrets.md). Changed only in an owner's PR that records the backtest result.
MODEL_IN_USE: ModelName = "core"

# Whether Claude-derived Scout overrides (and Members' notes) change advice (spec 43, "Scout
# overrides"). Off until the shadow comparison shows they beat no overrides on minutes MAE over
# at least 8 Gameweeks with at least 30 affected Footballer-Gameweeks; the owner turns it on by
# hand, in a PR that records that result.
CLAUDE_OVERRIDES_LIVE = False
# The shadow evidence that bar asks for, as ``/accuracy scout`` checks it.
CLAUDE_BAR_GAMEWEEKS = 8
CLAUDE_BAR_FOOTBALLER_GAMEWEEKS = 30


def _by_position(gkp: float, defender: float, mid: float, fwd: float) -> dict[Position, float]:
    return {"GKP": gkp, "DEF": defender, "MID": mid, "FWD": fwd}


@dataclass(frozen=True)
class XpSettings:
    # --- Horizon ---
    horizon: int = 5  # Gameweeks predicted, the next one included
    decay: float = 0.85  # weight of Gameweek next+i in the decayed sum is decay**i

    # --- Team goals ---
    # Goals a side is expected to score when a fixture has no expected goals yet.
    fallback_team_goals: float = 1.35
    # A club's own prior is the position prior times its attack (or defence) strength against
    # the league, clamped to this range.
    club_factor_range: tuple[float, float] = (0.6, 1.6)

    # --- Per-90 priors by position, and how hard rates are shrunk toward them ---
    prior_expected_goals: Mapping[Position, float] = field(
        default_factory=lambda: _by_position(0.0, 0.05, 0.15, 0.35)
    )
    prior_expected_assists: Mapping[Position, float] = field(
        default_factory=lambda: _by_position(0.01, 0.06, 0.13, 0.12)
    )
    prior_saves: Mapping[Position, float] = field(
        default_factory=lambda: _by_position(2.8, 0.0, 0.0, 0.0)
    )
    prior_bonus: Mapping[Position, float] = field(
        default_factory=lambda: _by_position(0.2, 0.25, 0.25, 0.3)
    )
    prior_defensive_contribution: Mapping[Position, float] = field(
        default_factory=lambda: _by_position(0.0, 9.5, 7.0, 3.5)
    )
    prior_yellow_cards: Mapping[Position, float] = field(
        default_factory=lambda: _by_position(0.03, 0.15, 0.15, 0.12)
    )
    prior_red_cards: Mapping[Position, float] = field(
        default_factory=lambda: _by_position(0.005, 0.005, 0.005, 0.005)
    )
    shrinkage_90s: float = 4.0  # this season's rate toward the Footballer's prior
    position_prior_90s: float = 6.0  # last season's rate toward the position and club prior
    prior_season_weight: float = 0.5  # last season's minutes count this much

    # --- Minutes ---
    recent_gameweeks: int = 6  # finished Gameweeks read for starts and minutes
    recent_decay: float = 0.8  # weight of a Gameweek k back is recent_decay**(k-1)
    start_prior_matches: float = 1.0  # pseudo-matches pulling the start rate to its prior
    # Gameweeks in a row without minutes that make a spell out of the side; once he has played
    # again, the spell's Gameweeks are left out of the start rate.
    absence_gameweeks: int = 3
    default_start_rate: float = 0.5  # start-rate prior with no previous season
    season_matches: int = 38  # to turn last season's starts into a start-rate prior
    minutes_if_started: Mapping[Position, float] = field(
        default_factory=lambda: _by_position(90.0, 84.0, 76.0, 74.0)
    )
    minutes_prior_starts: float = 2.0  # pseudo-starts pulling minutes-if-started to its prior
    # Off the bench: of the matches he does not start, the share he comes on in (the prior, and
    # the pseudo-matches pulling his own share toward it), and the minutes that brings (the
    # prior, and the pseudo-appearances pulling his own toward it).
    substitute_rate: Mapping[Position, float] = field(
        default_factory=lambda: _by_position(0.0, 0.2, 0.3, 0.3)
    )
    substitute_prior_matches: float = 2.0
    minutes_if_substitute: float = 20.0
    substitute_prior_appearances: float = 2.0
    # Start rate times 1 - rotation_strength * (1 - lineup stability), where stability is the
    # share of a club's recent starts taken by its 11 most-used starters.
    rotation_strength: float = 0.5
    congestion_hours: float = 96.0  # a club fixture this soon before another is congested
    congestion_factor: float = 0.9  # start rate multiplier in a congested fixture
    # Availability from FPL news: the next Gameweek uses chance_of_playing_*; each later one
    # recovers by this much, up to 1. Flags without a chance use the default below.
    news_recovery_per_gameweek: float = 0.25
    news_default_chance: Mapping[str, float] = field(
        default_factory=lambda: {"a": 1.0, "d": 0.5, "i": 0.0, "s": 0.0, "u": 0.0, "n": 0.0}
    )
    news_never_back: frozenset[str] = frozenset({"u", "n"})  # left the club, or on loan
    # P(60+ minutes | started) rises linearly from 0 at the first to 1 at the second.
    sixty_minutes_ramp: tuple[float, float] = (30.0, 90.0)

    # --- Regex Scout (``scout.py``) ---
    # Availability in the first Gameweek on or after an "Expected back" date.
    scout_first_back_availability: float = 0.5

    # --- Baseline ---
    baseline_recent_gameweeks: int = 5  # the last-5 average
    baseline_ep_next_weight: float = 0.5  # blend weight of rescaled ep_next
    baseline_ep_next_scale: float = 1.0  # rescaling of ep_next


DEFAULT_SETTINGS = XpSettings()


@dataclass(frozen=True)
class RatingSettings:
    """Team strength (``team_ratings.py``, ticket 46). Untuned defaults; the backtest tunes them."""

    # The league's goals per club per match before any evidence, and the home/away split.
    prior_home_goals: float = 1.5
    prior_away_goals: float = 1.2
    # Total goals assumed when the odds have no over/under 2.5 price.
    default_total_goals: float = 2.7
    # How much each signal counts in a side's target goals.
    goals_weight: float = 1.0
    odds_weight: float = 2.0
    match_xg_weight: float = 1.5
    fpl_xg_weight: float = 1.5
    # A match this many days old counts half as much as one played today.
    half_life_days: float = 120.0
    # Pseudo-matches pulling each club's ratings toward average, and the home advantage and
    # league mean toward their priors.
    club_prior_matches: float = 3.0
    home_prior_matches: float = 20.0
    base_prior_matches: float = 10.0
    iterations: int = 200


DEFAULT_RATING_SETTINGS = RatingSettings()


@dataclass(frozen=True)
class AdviceSettings:
    """The captain and bench tunables (spec 43, "Captain and bench"; tickets 51-53). The
    backtest reports them at these values and on a small grid around them."""

    # xP points: captain options this close to the top one are tied.
    tie_band: float = 0.3
    # The vice-captain must start with at least this probability.
    vice_start_probability_floor: float = 0.85
    # Points: the prior for sigma, the spread of the weekly points difference against a Rival;
    # sigma is shrunk toward it while fewer than ``sigma_full_gameweeks`` Gameweeks exist.
    sigma_prior: float = 15.0
    sigma_full_gameweeks: int = 8
    # Behind in a Mini-league: a differential captain within this share of the top xP.
    differential_allowance: float = 0.10
    # The Mini-league state, from z = lead / (sigma * sqrt(Gameweeks left)): ahead from
    # ``ahead_z`` up, behind from ``behind_z`` down, close between. Hopeless is at most
    # ``hopeless_z`` with no more than ``hopeless_gameweeks`` left. A differential captain is
    # only offered with no more than ``differential_gameweeks`` left.
    ahead_z: float = 1.0
    behind_z: float = -1.0
    hopeless_z: float = -2.0
    hopeless_gameweeks: int = 4
    differential_gameweeks: int = 6
    # A starter or sub less likely than this to start is likely to blank (/bench's warning).
    blank_start_probability: float = 0.5


DEFAULT_ADVICE_SETTINGS = AdviceSettings()
