"""Walk-forward: at each Gameweek's deadline, predict that Gameweek and the ones after it from
what was public then (a ``SeasonView``), with every predictor the report compares.

- **Core**: ``core_xp`` on a snapshot built from the view, with expected goals from the
  ``TeamRatings`` seam.
- **Baseline**: ``baseline_xp`` on the same snapshot.
- **ep_next**: FPL's expected points as the view has them (recorded for the Gameweek before,
  scaled to the deadline's fixtures); later Gameweeks repeat the per-fixture value for each of
  the club's fixtures.
- **Core and Baseline, 50/50**: the mean of the two, when the Baseline is computed.
- **Last-5 average**: average points over the last 5 finished Gameweeks (no row counts as 0),
  per club fixture in each predicted Gameweek.

``forecast`` reads only a view, so nothing after the deadline can reach a prediction.
"""

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace

from fplbot.backtest.ratings import FITTED_RATINGS, TeamRatings
from fplbot.backtest.season import Season, SeasonView, view_before
from fplbot.prediction.baseline import baseline_xp
from fplbot.prediction.scoring import scoring_rules_for
from fplbot.prediction.settings import DEFAULT_SETTINGS, XpSettings
from fplbot.prediction.snapshot import Snapshot
from fplbot.prediction.xp_model import core_xp
from fplbot.prediction.xp_table import XpTable

CORE = "Core"
BASELINE = "Baseline"
EP_NEXT = "ep_next"
LAST_5 = "Last-5 average"
BLEND = "Core and Baseline, 50/50"
PREDICTORS = (CORE, BASELINE, BLEND, EP_NEXT, LAST_5)
LONGEST_HORIZON = 8  # the longest horizon reported
LAST_N = 5


@dataclass(frozen=True)
class Forecast:
    """The predictions made at one Gameweek's deadline."""

    gameweek: int  # the deadline's Gameweek, predicted first
    gameweeks: tuple[int, ...]  # every Gameweek predicted, in order
    # predictor -> Footballer ID -> points per Gameweek of ``gameweeks``
    points: Mapping[str, Mapping[int, tuple[float, ...]]]
    # The Core model's start probability in the deadline's Gameweek (0 in a blank)
    start_probability: Mapping[int, float]
    # False when the history has no ``ep_next`` public before the deadline (none recorded for the
    # Gameweek before, or Gameweek 1), so the comparison the bar rests on can't be made there
    ep_next_published: bool = True


def walk_forward(
    season: Season,
    ratings: TeamRatings = FITTED_RATINGS,
    settings: XpSettings = DEFAULT_SETTINGS,
    *,
    baseline: bool = True,
    gameweeks: Iterable[int] | None = None,
) -> tuple[Forecast, ...]:
    """A forecast at every Gameweek's deadline (or at ``gameweeks``')."""
    deadlines = gameweeks if gameweeks is not None else range(1, season.last_gameweek + 1)
    return tuple(
        forecast(view_before(season, gw), ratings, settings, baseline=baseline) for gw in deadlines
    )


def forecast(
    view: SeasonView,
    ratings: TeamRatings = FITTED_RATINGS,
    settings: XpSettings = DEFAULT_SETTINGS,
    *,
    baseline: bool = True,
) -> Forecast:
    settings = replace(settings, horizon=LONGEST_HORIZON)
    snapshot = Snapshot(
        season=view.season,
        next_gameweek=view.gameweek,
        scoring=scoring_rules_for(view.season),
        footballers=view.footballers,
        fixtures=ratings.rate(view),
        stats=view.stats,
        priors=view.priors,
        last_gameweek=view.last_gameweek,
    )
    core = core_xp(snapshot, (), settings)
    gameweeks = core.gameweeks
    points: dict[str, Mapping[int, tuple[float, ...]]] = {CORE: _table_points(core)}
    if baseline:
        points[BASELINE] = _table_points(baseline_xp(snapshot, (), settings))
        points[BLEND] = {
            f: tuple((c + b) / 2 for c, b in zip(xp, points[BASELINE][f], strict=True))
            for f, xp in points[CORE].items()
        }
    fixtures = Counter[tuple[int, int]]()
    for f in view.fixtures:
        fixtures[f.home_club_id, f.gameweek] += 1
        fixtures[f.away_club_id, f.gameweek] += 1
    points[EP_NEXT] = {
        f.id: tuple(
            (f.ep_next or 0.0)
            if gw == view.gameweek
            else (f.ep_next or 0.0)
            / max(1, fixtures[f.club_id, view.gameweek])
            * fixtures[f.club_id, gw]
            for gw in gameweeks
        )
        for f in view.footballers
    }
    recent = _last_n_average(view)
    points[LAST_5] = {
        f.id: tuple(recent.get(f.id, 0.0) * fixtures[f.club_id, gw] for gw in gameweeks)
        for f in view.footballers
    }
    return Forecast(
        gameweek=view.gameweek,
        gameweeks=gameweeks,
        points=points,
        start_probability={
            f.id: max(
                (
                    r.start_probability
                    for r in core.fixtures_of(f.id)
                    if r.gameweek == view.gameweek
                ),
                default=0.0,
            )
            for f in view.footballers
        },
        ep_next_published=any(f.ep_next is not None for f in view.footballers),
    )


def _table_points(table: XpTable) -> dict[int, tuple[float, ...]]:
    ids = sorted({row.footballer_id for row in table.by_gameweek})
    return {f: tuple(table.gameweek(f, gw).xp for gw in table.gameweeks) for f in ids}


def _last_n_average(view: SeasonView) -> dict[int, float]:
    window = range(max(1, view.gameweek - LAST_N), view.gameweek)
    if not window:
        return {}
    totals = Counter[int]()
    for row in view.stats:
        if row.gameweek in window:
            totals[row.footballer_id] += row.total_points
    return {f: total / len(window) for f, total in totals.items()}
