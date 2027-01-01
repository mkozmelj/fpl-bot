"""Scoring forecasts against what happened (spec 43, "Metrics").

For a horizon of h Gameweeks, each deadline's window is its first h predicted Gameweeks (only
complete windows count). A Footballer is scored in a window when he appeared (played a minute)
in it; prediction and outcome are his summed points over the window.

- **MAE**: mean absolute error over every scored Footballer-window.
- **Rank correlation**: Spearman's, between predicted and actual points across the Footballers
  scored at one deadline, averaged over the deadlines.
- **Buckets** (OpenFPL's secondary view, next Gameweek only): MAE where the actual points were
  0-2 and where they were 3 or more.

Those score everyone who appeared, late substitutes included. ``picks`` scores what a manager
uses a forecast for, choosing between the Footballers rated highest:

- **Top picks**: the mean actual points, over the window, of the 30 Footballers a predictor
  rates highest at a deadline (whether or not they went on to play), averaged over deadlines.
- **Rank correlation among contenders**: Spearman's over the 150 Footballers the predictors
  together rate highest at the deadline (by the mean of their forecasts), so every predictor is
  ranked on the same pool.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from fplbot.backtest.season import Season
from fplbot.backtest.walk import PREDICTORS, Forecast
from fplbot.prediction.metrics import spearman

LOW_BUCKET_MAX = 2  # 0-2 points, versus 3+
TOP_PICKS = 30  # Footballers a predictor rates highest
CONTENDERS = 150  # Footballers the predictors together rate highest
REGULAR_MINUTES = 60  # a Footballer who played this long in a Gameweek (the look-ahead check)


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


@dataclass(frozen=True)
class Picks:
    top_points: float  # mean actual points of the top picks, averaged over deadlines
    contender_rank_correlation: float | None
    deadlines: int
    per_deadline: tuple[float, ...]  # the top picks' mean points at each deadline, in order


@dataclass(frozen=True)
class LookAheadCheck:
    """Spearman's, over Footballers who played ``REGULAR_MINUTES`` in a Gameweek, between the
    ``ep_next`` the history records for that Gameweek and his points in it, and between the same
    ``ep_next`` and his points a Gameweek later. A forecast made before the deadline can't be
    much closer to its own Gameweek than to the next."""

    same_gameweek: float | None
    next_gameweek: float | None
    rows: int


def picks(
    season: Season, forecasts: Sequence[Forecast], predictor: str, horizon: int
) -> Picks | None:
    """None when no deadline has a complete window of ``horizon`` Gameweeks."""
    tops: list[float] = []
    correlations: list[float] = []
    for forecast in forecasts:
        if len(forecast.gameweeks) < horizon:
            continue
        window = forecast.gameweeks[:horizon]
        predicted = {f: sum(xp[:horizon]) for f, xp in forecast.points[predictor].items()}

        def actual(footballer_id: int, window: tuple[int, ...] = window) -> float:
            outcomes = (season.outcome(footballer_id, gw) for gw in window)
            return float(sum(o.total_points for o in outcomes if o is not None))

        top = sorted(predicted, key=lambda f: (-predicted[f], f))[:TOP_PICKS]
        if not top:
            continue
        tops.append(sum(actual(f) for f in top) / len(top))
        pool = _contenders(forecast, horizon)
        rho = spearman([predicted.get(f, 0.0) for f in pool], [actual(f) for f in pool])
        if rho is not None:
            correlations.append(rho)
    if not tops:
        return None
    return Picks(
        top_points=sum(tops) / len(tops),
        contender_rank_correlation=(
            sum(correlations) / len(correlations) if correlations else None
        ),
        deadlines=len(tops),
        per_deadline=tuple(tops),
    )


def _contenders(forecast: Forecast, horizon: int) -> list[int]:
    present = [p for p in PREDICTORS if p in forecast.points]
    rating: dict[int, float] = {}
    for predictor in present:
        for footballer_id, xp in forecast.points[predictor].items():
            rating[footballer_id] = rating.get(footballer_id, 0.0) + sum(xp[:horizon])
    return sorted(rating, key=lambda f: (-rating[f], f))[:CONTENDERS]


def recorded_ep_next_check(season: Season) -> LookAheadCheck:
    points = {(r.footballer_id, r.gameweek): r.stats.total_points for r in season.history}
    recorded = {r.gameweek for r in season.history if r.ep_next}  # not every Gameweek has any
    ep_next: list[float] = []
    same: list[float] = []
    later: list[float] = []
    for row in season.history:
        following = points.get((row.footballer_id, row.gameweek + 1))
        if (
            row.gameweek in recorded
            and row.ep_next is not None
            and row.stats.minutes >= REGULAR_MINUTES
            and following is not None
        ):
            ep_next.append(row.ep_next)
            same.append(float(row.stats.total_points))
            later.append(float(following))
    return LookAheadCheck(spearman(ep_next, same), spearman(ep_next, later), len(ep_next))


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
