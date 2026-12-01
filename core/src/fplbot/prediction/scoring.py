"""A season's FPL scoring rules, as an input to the xP model (spec 43, "Scoring rules differ by
season"). Defensive contribution points started in 2025/26, so 2024/25 is scored without them.

FPL publishes the live table in ``bootstrap-static`` ``game_config.scoring``; these constants are
the two seasons the backtest needs, and ``scoring_rules_for`` picks one by season key.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

type Position = Literal["GKP", "DEF", "MID", "FWD"]


@dataclass(frozen=True)
class ScoringRules:
    """Points per event, by position where FPL makes them depend on it."""

    playing: int  # for playing at all (1 to 59 minutes)
    playing_60: int  # instead of ``playing`` for 60 minutes or more
    goal: Mapping[Position, int]
    assist: int
    clean_sheet: Mapping[Position, int]  # needs 60 minutes
    per_2_goals_conceded: Mapping[Position, int]  # negative
    per_3_saves: int
    yellow_card: int  # negative
    red_card: int  # negative
    # Actions needed in one match for ``defensive_contribution_points`` (CBIT for defenders,
    # CBIRT for midfielders and forwards); ``None`` for a season without the rule.
    defensive_contribution_threshold: Mapping[Position, int] | None
    defensive_contribution_points: int


SCORING_2024_25 = ScoringRules(
    playing=1,
    playing_60=2,
    goal={"GKP": 10, "DEF": 6, "MID": 5, "FWD": 4},
    assist=3,
    clean_sheet={"GKP": 4, "DEF": 4, "MID": 1, "FWD": 0},
    per_2_goals_conceded={"GKP": -1, "DEF": -1, "MID": 0, "FWD": 0},
    per_3_saves=1,
    yellow_card=-1,
    red_card=-3,
    defensive_contribution_threshold=None,
    defensive_contribution_points=0,
)

SCORING_2025_26 = ScoringRules(
    playing=1,
    playing_60=2,
    goal={"GKP": 10, "DEF": 6, "MID": 5, "FWD": 4},
    assist=3,
    clean_sheet={"GKP": 4, "DEF": 4, "MID": 1, "FWD": 0},
    per_2_goals_conceded={"GKP": -1, "DEF": -1, "MID": 0, "FWD": 0},
    per_3_saves=1,
    yellow_card=-1,
    red_card=-3,
    defensive_contribution_threshold={"DEF": 10, "MID": 12, "FWD": 12},
    defensive_contribution_points=2,
)


def scoring_rules_for(season: str) -> ScoringRules:
    """The rules for a season key such as ``"2025-26"``: defensive contribution from 2025/26 on."""
    return SCORING_2025_26 if season >= "2025-26" else SCORING_2024_25
