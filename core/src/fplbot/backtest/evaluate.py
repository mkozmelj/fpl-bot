"""Scoring forecasts against what happened (spec 43, "Metrics").

For a horizon of h Gameweeks, each deadline's window is its first h predicted Gameweeks (only
complete windows count). A Footballer is scored in a window when he appeared (played a minute)
in it; prediction and outcome are his summed points over the window.

- **MAE**: mean absolute error over every scored Footballer-window.
- **Rank correlation**: Spearman's, between predicted and actual points across the Footballers
  scored at one deadline, averaged over the deadlines.
- **Buckets** (OpenFPL's secondary view, next Gameweek only): MAE where the actual points were
  0-2 and where they were 3 or more.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass

from fplbot.backtest.season import Season
from fplbot.backtest.walk import Forecast

LOW_BUCKET_MAX = 2  # 0-2 points, versus 3+


@dataclass(frozen=True)
class Score:
    mae: float
    rank_correlation: float | None  # None when no deadline had enough to rank
    scored: int  # Footballer-windows
    deadlines: int


@dataclass(frozen=True)
class Buckets:
    low_mae: float | None  # actual 0-2 points
    low_count: int
    high_mae: float | None  # actual 3+ points
    high_count: int


def scored_pairs(
    season: Season, forecast: Forecast, predictor: str, horizon: int
) -> list[tuple[float, float]]:
    """(predicted, actual) per Footballer who appeared in the deadline's window."""
    if len(forecast.gameweeks) < horizon:
        return []
    window = forecast.gameweeks[:horizon]
    pairs: list[tuple[float, float]] = []
    for footballer_id, points in forecast.points[predictor].items():
        outcomes = [o for gw in window if (o := season.outcome(footballer_id, gw)) is not None]
        if any(o.minutes > 0 for o in outcomes):
            actual = sum(o.total_points for o in outcomes)
            pairs.append((sum(points[:horizon]), float(actual)))
    return pairs


def score(
    season: Season, forecasts: Sequence[Forecast], predictor: str, horizon: int
) -> Score | None:
    """None when no deadline has a complete window of ``horizon`` Gameweeks."""
    errors: list[float] = []
    correlations: list[float] = []
    deadlines = 0
    for forecast in forecasts:
        pairs = scored_pairs(season, forecast, predictor, horizon)
        if not pairs:
            continue
        deadlines += 1
        errors.extend(abs(p - a) for p, a in pairs)
        rho = spearman([p for p, _ in pairs], [a for _, a in pairs])
        if rho is not None:
            correlations.append(rho)
    if not errors:
        return None
    return Score(
        mae=sum(errors) / len(errors),
        rank_correlation=sum(correlations) / len(correlations) if correlations else None,
        scored=len(errors),
        deadlines=deadlines,
    )


def buckets(season: Season, forecasts: Sequence[Forecast], predictor: str) -> Buckets:
    low: list[float] = []
    high: list[float] = []
    for forecast in forecasts:
        for predicted, actual in scored_pairs(season, forecast, predictor, 1):
            (low if actual <= LOW_BUCKET_MAX else high).append(abs(predicted - actual))
    return Buckets(
        low_mae=sum(low) / len(low) if low else None,
        low_count=len(low),
        high_mae=sum(high) / len(high) if high else None,
        high_count=len(high),
    )


def spearman(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    """Spearman's rank correlation (ties get their average rank); None if either side has no
    spread or there are fewer than 3 values."""
    if len(xs) < 3:
        return None
    return _pearson(_ranks(xs), _ranks(ys))


def _ranks(values: Sequence[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def _pearson(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    n = len(xs)
    mean_x, mean_y = sum(xs) / n, sum(ys) / n
    cov = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys, strict=True))
    var_x = sum((x - mean_x) ** 2 for x in xs)
    var_y = sum((y - mean_y) ** 2 for y in ys)
    if var_x == 0 or var_y == 0:
        return None
    return cov / math.sqrt(var_x * var_y)
