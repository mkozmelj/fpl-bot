"""The captain and bench settings (``AdviceSettings``) at their defaults and on a small grid
around them, measured on the tuning season's Core forecasts for the next Gameweek.

The history has no Squads or Rivals, so each setting is measured on the whole pool of listed
Footballers, as a proxy for the choice it controls:

- **Tie band**: how often options within the band of the top xP exist, and how many points the
  top xP option scored more than the others in the band (a large edge says the band ties options
  that are not really level).
- **Start-probability floor**: how many Footballers pass it per deadline, and the share of those
  who then started.
- **Likely-blank threshold** (/bench's warning): among Footballers the model gives some chance
  of starting but less than the threshold, how many there are and the share who didn't start.
- **Differential allowance**: how often a second option is within the allowance of the top xP,
  and the points it scored minus the top option's.
- **Sigma prior**: needs Rivals' weekly points, which the history lacks; not scored here.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from fplbot.backtest.season import Season
from fplbot.backtest.walk import CORE, Forecast
from fplbot.prediction.settings import DEFAULT_ADVICE_SETTINGS, AdviceSettings
from fplbot.prediction.snapshot import GameweekStatsIn

TIE_BANDS = (0.1, 0.2, 0.3, 0.4, 0.5)
START_PROBABILITY_FLOORS = (0.75, 0.8, 0.85, 0.9, 0.95)
BLANK_THRESHOLDS = (0.3, 0.4, 0.5, 0.6, 0.7)
SIGMA_PRIORS = (10.0, 12.5, 15.0, 17.5, 20.0)
DIFFERENTIAL_ALLOWANCES = (0.05, 0.10, 0.15, 0.20)


@dataclass(frozen=True)
class GridTable:
    setting: str  # the AdviceSettings field
    title: str
    columns: tuple[str, ...]  # after the setting's own column
    # (value, measures); an int measure is a count
    rows: tuple[tuple[float, tuple[float | None, ...]], ...]
    default: float
    note: str = ""


def advice_grid(
    season: Season,
    forecasts: Sequence[Forecast],
    defaults: AdviceSettings = DEFAULT_ADVICE_SETTINGS,
) -> tuple[GridTable, ...]:
    ranked = [_ranked(season, f) for f in forecasts]
    return (
        GridTable(
            setting="tie_band",
            title="Captain tie band (xP points)",
            columns=("Deadlines with a tie", "Options tied (mean)", "Top option's edge (pts)"),
            rows=tuple((band, _tie_band(ranked, band)) for band in TIE_BANDS),
            default=defaults.tie_band,
        ),
        GridTable(
            setting="vice_start_probability_floor",
            title="Vice-captain start-probability floor",
            columns=("Passing per deadline (mean)", "Of those, started"),
            rows=tuple(
                (floor, _floor(season, forecasts, floor)) for floor in START_PROBABILITY_FLOORS
            ),
            default=defaults.vice_start_probability_floor,
        ),
        GridTable(
            setting="blank_start_probability",
            title="Likely-blank start probability (bench warning)",
            columns=("Below per deadline (mean)", "Of those, didn't start"),
            rows=tuple(
                (threshold, _blanks(season, forecasts, threshold)) for threshold in BLANK_THRESHOLDS
            ),
            default=defaults.blank_start_probability,
        ),
        GridTable(
            setting="differential_allowance",
            title="Differential allowance (share of the top xP)",
            columns=("Deadlines with an option", "Option minus top option (pts)"),
            rows=tuple((share, _differential(ranked, share)) for share in DIFFERENTIAL_ALLOWANCES),
            default=defaults.differential_allowance,
        ),
        GridTable(
            setting="sigma_prior",
            title="Sigma prior (points)",
            columns=(),
            rows=tuple((sigma, ()) for sigma in SIGMA_PRIORS),
            default=defaults.sigma_prior,
            note="Not scored: it needs Rivals' weekly points, which the history lacks.",
        ),
    )


def _ranked(season: Season, forecast: Forecast) -> list[tuple[float, float]]:
    """(next-Gameweek Core xP, actual points), best xP first."""
    return sorted(
        (
            (points[0], float(_points(season.outcome(footballer_id, forecast.gameweek))))
            for footballer_id, points in forecast.points[CORE].items()
            if points and points[0] > 0
        ),
        reverse=True,
    )


def _points(outcome: GameweekStatsIn | None) -> int:
    return outcome.total_points if outcome is not None else 0


def _mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _tie_band(
    ranked: Sequence[Sequence[tuple[float, float]]], band: float
) -> tuple[float | None, ...]:
    tied_counts: list[float] = []
    edges: list[float] = []
    for options in ranked:
        if not options:
            continue
        top_xp, top_actual = options[0]
        others = [actual for xp, actual in options[1:] if xp >= top_xp - band]
        tied_counts.append(1 + len(others))
        if others:
            edges.append(top_actual - sum(others) / len(others))
    return (len(edges), _mean(tied_counts), _mean(edges))


def _floor(season: Season, forecasts: Sequence[Forecast], floor: float) -> tuple[float | None, ...]:
    passing: list[float] = []
    started: list[float] = []
    for forecast in forecasts:
        chosen = [f for f, p in forecast.start_probability.items() if p >= floor]
        passing.append(len(chosen))
        for footballer_id in chosen:
            outcome = season.outcome(footballer_id, forecast.gameweek)
            started.append(1.0 if outcome is not None and _started(outcome) else 0.0)
    return (_mean(passing), _mean(started))


def _blanks(
    season: Season, forecasts: Sequence[Forecast], threshold: float
) -> tuple[float | None, ...]:
    below: list[float] = []
    missed: list[float] = []
    for forecast in forecasts:
        chosen = [f for f, p in forecast.start_probability.items() if 0 < p < threshold]
        below.append(len(chosen))
        for footballer_id in chosen:
            outcome = season.outcome(footballer_id, forecast.gameweek)
            missed.append(0.0 if outcome is not None and _started(outcome) else 1.0)
    return (_mean(below), _mean(missed))


def _started(outcome: GameweekStatsIn) -> bool:
    return outcome.starts > 0 if outcome.starts is not None else outcome.minutes >= 60


def _differential(
    ranked: Sequence[Sequence[tuple[float, float]]], share: float
) -> tuple[float | None, ...]:
    gains: list[float] = []
    for options in ranked:
        if len(options) < 2:
            continue
        (top_xp, top_actual), (xp, actual) = options[0], options[1]
        if xp >= (1 - share) * top_xp:
            gains.append(actual - top_actual)
    return (len(gains), _mean(gains))
