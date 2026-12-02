"""How well the xP forecasts did on this season's finished Gameweeks (ticket 58): pure
(``store/accuracy.py`` reads what is scored).

Scored in a Gameweek: the Footballers its deadline -90 run listed with an ``ep_next`` who played
at least a minute, the same ones for every predictor. As in the backtest, MAE pools every
Footballer-Gameweek and the season's rank correlation is Spearman's per Gameweek, averaged.

The live bar is the backtest's: the Core model beats ``ep_next`` on both MAE and rank
correlation.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from fplbot.prediction.metrics import meets_bar, spearman
from fplbot.store.accuracy import DeadlineForecast

CORE = "core"
BASELINE = "baseline"
EP_NEXT = "ep_next"
LAST_5 = "last_5"
PREDICTORS = (CORE, BASELINE, EP_NEXT, LAST_5)
LAST_N = 5  # Gameweeks in the last-5 average


@dataclass(frozen=True)
class Scored:
    """One Footballer's Gameweek."""

    footballer_id: int
    points: int  # what he scored
    # predictor -> predicted points; one without a forecast is left out
    predicted: Mapping[str, float]


@dataclass(frozen=True)
class GameweekResult:
    gameweek: int
    scored: tuple[Scored, ...]


@dataclass(frozen=True)
class Score:
    mae: float | None
    rank_correlation: float | None


def result(forecast: DeadlineForecast) -> GameweekResult:
    """The Footballers scored in the forecast's Gameweek, with every predictor's figure."""
    gameweek = forecast.gameweek
    earlier = sorted(gw for gw in forecast.stats if gw < gameweek)[-LAST_N:]
    scored: list[Scored] = []
    for footballer in forecast.footballers:
        row = forecast.stats[gameweek].get(footballer.footballer_id)
        if footballer.ep_next is None or row is None or row.minutes == 0:
            continue
        fixtures = forecast.fixtures.get(footballer.footballer_id, ())
        predicted = {
            CORE: sum(f.core_xp for f in fixtures),
            BASELINE: sum(f.baseline_xp for f in fixtures),
            EP_NEXT: footballer.ep_next,
        }
        if earlier:  # as the backtest's: the average points, per fixture
            recent = sum(
                played.total_points
                for gw in earlier
                if (played := forecast.stats[gw].get(footballer.footballer_id)) is not None
            )
            predicted[LAST_5] = recent / len(earlier) * len(fixtures)
        scored.append(Scored(footballer.footballer_id, row.total_points, predicted))
    return GameweekResult(gameweek, tuple(scored))


def score(gameweeks: Sequence[GameweekResult], predictor: str) -> Score:
    """``predictor`` over ``gameweeks`` (one, or the season to date)."""
    errors: list[float] = []
    correlations: list[float] = []
    for result in gameweeks:
        pairs = [
            (s.predicted[predictor], float(s.points))
            for s in result.scored
            if predictor in s.predicted
        ]
        errors.extend(abs(p - a) for p, a in pairs)
        rho = spearman([p for p, _ in pairs], [a for _, a in pairs])
        if rho is not None:
            correlations.append(rho)
    return Score(_mean(errors), _mean(correlations))


@dataclass(frozen=True)
class Bar:
    """The Core model against ``ep_next`` over some Gameweeks."""

    core: Score
    ep_next: Score

    @property
    def met(self) -> bool:
        return meets_bar(self.core, self.ep_next)


def bar(gameweeks: Sequence[GameweekResult]) -> Bar:
    return Bar(score(gameweeks, CORE), score(gameweeks, EP_NEXT))


def _mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None
