"""A small grid over the xP model's most influential settings, scored on the tuning season only
(spec 43: settings are tuned on 2024/25; 2025/26 is the untouched check). Each row changes one
setting from its default; the owner moves a default in ``prediction/settings.py`` only on a
clear win.
"""

from dataclasses import dataclass, replace

from fplbot.backtest.evaluate import Score, score
from fplbot.backtest.ratings import TeamRatings
from fplbot.backtest.season import Season
from fplbot.backtest.walk import CORE, walk_forward
from fplbot.prediction.settings import DEFAULT_SETTINGS, XpSettings

XP_GRID: tuple[tuple[str, tuple[float, ...]], ...] = (
    ("shrinkage_90s", (2.0, 8.0)),
    ("recent_decay", (0.6, 0.9)),
    ("rotation_strength", (0.25, 0.75)),
    ("start_prior_matches", (0.5, 2.0)),
)


@dataclass(frozen=True)
class TuningRow:
    setting: str | None  # None: every setting at its default
    value: float | None
    score: Score | None  # the Core model, next Gameweek


def tune(
    season: Season, ratings: TeamRatings, defaults: XpSettings = DEFAULT_SETTINGS
) -> tuple[TuningRow, ...]:
    def core_score(settings: XpSettings) -> Score | None:
        return score(season, walk_forward(season, ratings, settings, baseline=False), CORE, 1)

    rows = [TuningRow(None, None, core_score(defaults))]
    for setting, values in XP_GRID:
        for value in values:
            changed = replace(defaults, **{setting: value})
            rows.append(TuningRow(setting, value, core_score(changed)))
    return tuple(rows)
