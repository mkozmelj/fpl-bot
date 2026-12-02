"""A small grid over the most influential xP and team-strength settings, scored on the tuning
season only (spec 43: settings are tuned on 2024/25; 2025/26 is the untouched check). Each row
changes one setting from its default; the owner moves a default in ``prediction/settings.py``
only on a clear win.
"""

from dataclasses import dataclass, replace

from fplbot.backtest.evaluate import Score, score
from fplbot.backtest.ratings import FittedRatings, TeamRatings
from fplbot.backtest.season import Season
from fplbot.backtest.walk import CORE, walk_forward
from fplbot.prediction.settings import (
    DEFAULT_RATING_SETTINGS,
    DEFAULT_SETTINGS,
    RatingSettings,
    XpSettings,
)

XP_GRID: tuple[tuple[str, tuple[float, ...]], ...] = (
    ("shrinkage_90s", (2.0, 8.0)),
    ("recent_decay", (0.6, 0.9)),
    ("rotation_strength", (0.25, 0.75)),
    ("start_prior_matches", (0.5, 2.0)),
)
# Team strength (``RatingSettings``), used only when the run uses ticket 46's fit.
RATING_GRID: tuple[tuple[str, tuple[float, ...]], ...] = (
    ("half_life_days", (60.0, 240.0)),
    ("odds_weight", (1.0, 4.0)),
    ("club_prior_matches", (1.5, 6.0)),
)


@dataclass(frozen=True)
class TuningRow:
    setting: str | None  # None: every setting at its default
    value: float | None
    score: Score | None  # the Core model, next Gameweek
    settings_class: str = ""  # "XpSettings" or "RatingSettings"


def tune(
    season: Season,
    ratings: TeamRatings,
    defaults: XpSettings = DEFAULT_SETTINGS,
    rating_defaults: RatingSettings = DEFAULT_RATING_SETTINGS,
) -> tuple[TuningRow, ...]:
    def core_score(settings: XpSettings, with_ratings: TeamRatings) -> Score | None:
        forecasts = walk_forward(season, with_ratings, settings, baseline=False)
        return score(season, forecasts, CORE, 1)

    rows = [TuningRow(None, None, core_score(defaults, ratings))]
    for setting, values in XP_GRID:
        for value in values:
            changed = replace(defaults, **{setting: value})
            rows.append(TuningRow(setting, value, core_score(changed, ratings), "XpSettings"))
    if isinstance(ratings, FittedRatings):
        for setting, values in RATING_GRID:
            for value in values:
                fit = FittedRatings(replace(rating_defaults, **{setting: value}))
                rows.append(TuningRow(setting, value, core_score(defaults, fit), "RatingSettings"))
    return tuple(rows)
