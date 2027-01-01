"""The backtest's Markdown report, which the owner pastes into the Core switch-over PR. It opens
with one "bar met / bar not met" line per season (spec 43, "Bar to ship")."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from fplbot.backtest.advice_grid import GridTable
from fplbot.backtest.evaluate import (
    CONTENDERS,
    REGULAR_MINUTES,
    TOP_PICKS,
    Buckets,
    LookAheadCheck,
    Picks,
    Score,
    buckets,
    picks,
    recorded_ep_next_check,
    score,
)
from fplbot.backtest.season import Season
from fplbot.backtest.tune import TuningRow
from fplbot.backtest.walk import BASELINE, CORE, EP_NEXT, PREDICTORS, Forecast
from fplbot.prediction.metrics import meets_bar

HORIZONS = (3, 5, 8)  # Gameweeks, besides the next one
PICK_HORIZONS = (1, 5)  # the next Gameweek (captain, lineup) and a transfer plan's length


@dataclass(frozen=True)
class SeasonResult:
    season: str  # "2024-25"
    role: str  # "tuning season" or "check season"
    deadlines: int
    left_out: tuple[int, ...]  # deadlines' Gameweeks without ep_next, in no score
    scores: Mapping[tuple[str, int], Score | None]  # (predictor, horizon)
    buckets: Mapping[str, Buckets]
    picks: Mapping[tuple[str, int], Picks | None]  # (predictor, horizon in PICK_HORIZONS)
    look_ahead: LookAheadCheck

    @property
    def label(self) -> str:
        return f"{self.season[:4]}/{self.season[5:]} ({self.role})"

    @property
    def bar_met(self) -> bool:
        """The Core model beats ``ep_next`` on both MAE and rank correlation, next Gameweek."""
        return meets_bar(self.scores[CORE, 1], self.scores[EP_NEXT, 1])


def season_result(season: Season, role: str, forecasts: Sequence[Forecast]) -> SeasonResult:
    """Every predictor scored on the same deadlines: those with ``ep_next`` in the history."""
    predictors = [p for p in PREDICTORS if forecasts and p in forecasts[0].points]
    scored = [f for f in forecasts if f.ep_next_published]
    return SeasonResult(
        season=season.season,
        role=role,
        deadlines=len(forecasts),
        left_out=tuple(f.gameweek for f in forecasts if not f.ep_next_published),
        scores={(p, h): score(season, scored, p, h) for p in predictors for h in (1, *HORIZONS)},
        buckets={p: buckets(season, scored, p) for p in predictors},
        picks={(p, h): picks(season, scored, p, h) for p in predictors for h in PICK_HORIZONS},
        look_ahead=recorded_ep_next_check(season),
    )


def render(
    results: Sequence[SeasonResult],
    grid: Sequence[GridTable],
    tuning: Sequence[TuningRow],
    *,
    ratings: str,
    generated: datetime,
) -> str:
    lines = [
        "# Backtest: the Core xP model against `ep_next`",
        "",
        "Bar to ship (spec 43): beat `ep_next` on both MAE and rank correlation, in each season "
        "separately, on the next Gameweek's predictions. `ep_next` here is the one public before "
        'the deadline: see "How this was measured".',
        "",
        *(_bar_line(r) for r in results),
        "",
        f"Generated {generated:%Y-%m-%d %H:%M} UTC by `python -m fplbot backtest`. "
        f"Team ratings: {ratings}. Settings: the defaults in `prediction/settings.py`.",
    ]
    for result in results:
        lines += _season_section(result)
    tuning_label = next((r.label for r in results if r.role == "tuning season"), "")
    if grid:
        lines += ["", f"## Captain and bench settings, {tuning_label}", ""]
        lines += [
            "Measured on the whole pool of Footballers (the history has no Squads or Rivals), "
            "from the Core model's next-Gameweek forecasts. The default is in bold.",
        ]
        for table in grid:
            lines += _grid_section(table)
    if tuning:
        lines += ["", f"## Settings grid, {tuning_label}", ""]
        lines += [
            "The Core model on the next Gameweek, one setting changed at a time. Tune on this "
            "season only; move a default only on a clear win.",
            "",
            "| Setting | Value | MAE | Rank correlation |",
            "|---|---:|---:|---:|",
        ]
        for row in tuning:
            name = f"`{row.settings_class}.{row.setting}`" if row.setting else "all defaults"
            value = _number(row.value, 2) if row.value is not None else ""
            mae = _number(row.score.mae if row.score else None)
            rho = _number(row.score.rank_correlation if row.score else None)
            lines.append(f"| {name} | {value} | {mae} | {rho} |")
    lines += ["", "## How this was measured", "", *_method(results)]
    return "\n".join(lines) + "\n"


def _bar_line(result: SeasonResult) -> str:
    status = "bar met" if result.bar_met else "bar not met"
    core, ep_next = result.scores[CORE, 1], result.scores[EP_NEXT, 1]
    detail = (
        f"Core MAE {_number(core.mae if core else None)} against `ep_next` "
        f"{_number(ep_next.mae if ep_next else None)} (lower is better); rank correlation "
        f"{_number(core.rank_correlation if core else None)} against "
        f"{_number(ep_next.rank_correlation if ep_next else None)} (higher is better)"
    )
    return f"- **{result.label}: {status}**: {detail}."


def _season_section(result: SeasonResult) -> list[str]:
    predictors = [p for p in PREDICTORS if (p, 1) in result.scores]
    lines = [
        "",
        f"## {result.label}",
        "",
        _deadlines_line(result),
        "",
        "### Next Gameweek",
        "",
        "| Predictor | MAE | Rank correlation | Scored | MAE, 0-2 points | MAE, 3+ points |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for p in predictors:
        s, b = result.scores[p, 1], result.buckets[p]
        lines.append(
            f"| {_name(p)} | {_number(s.mae if s else None)} | "
            f"{_number(s.rank_correlation if s else None)} | {s.scored if s else 0} | "
            f"{_number(b.low_mae)} ({b.low_count}) | {_number(b.high_mae)} ({b.high_count}) |"
        )
    lines += _picks_section(result, predictors)
    lines += [
        "",
        "### Horizons",
        "",
        "Summed points over the deadline's first 3, 5 or 8 Gameweeks.",
        "",
        "| Horizon | Predictor | MAE | Rank correlation | Scored |",
        "|---:|---|---:|---:|---:|",
    ]
    for h in HORIZONS:
        for p in predictors:
            s = result.scores[p, h]
            lines.append(
                f"| {h} | {_name(p)} | {_number(s.mae if s else None)} | "
                f"{_number(s.rank_correlation if s else None)} | {s.scored if s else 0} |"
            )
    return lines


def _deadlines_line(result: SeasonResult) -> str:
    walked = f"{result.deadlines} deadlines walked forward"
    if not result.left_out:
        return f"{walked}; all {result.deadlines} scored."
    plural = "s" if len(result.left_out) > 1 else ""
    gameweeks = ", ".join(str(gw) for gw in result.left_out)
    return (
        f"{walked}; {result.deadlines - len(result.left_out)} scored. Left out, as the history "
        f"has no `ep_next` public before them: Gameweek{plural} {gameweeks}."
    )


def _picks_section(result: SeasonResult, predictors: Sequence[str]) -> list[str]:
    lines = [
        "",
        "### Picks",
        "",
        f"What choosing by each predictor would have returned: the mean actual points of the "
        f"{TOP_PICKS} Footballers it rated highest, and its rank correlation among the "
        f"{CONTENDERS} Footballers the predictors together rated highest. Context, not part of "
        "the bar.",
        "",
        f"| Gameweeks | Predictor | Top {TOP_PICKS}, mean points | "
        f"Rank correlation, top {CONTENDERS} | Deadlines |",
        "|---:|---|---:|---:|---:|",
    ]
    for h in PICK_HORIZONS:
        for p in predictors:
            found = result.picks.get((p, h))
            lines.append(
                f"| {h} | {_name(p)} | {_number(found.top_points if found else None)} | "
                f"{_number(found.contender_rank_correlation if found else None)} | "
                f"{found.deadlines if found else 0} |"
            )
    for h in PICK_HORIZONS:
        core, baseline = result.picks.get((CORE, h)), result.picks.get((BASELINE, h))
        if core and baseline:
            pairs = list(zip(core.per_deadline, baseline.per_deadline, strict=True))
            ahead = sum(c > b for c, b in pairs)
            over = "the next Gameweek" if h == 1 else f"{h} Gameweeks"
            lines += [
                "",
                f"Over {over}, the Core model's top {TOP_PICKS} outscored the Baseline's at "
                f"{ahead} of {len(pairs)} deadlines.",
            ]
    return lines


def _grid_section(table: GridTable) -> list[str]:
    lines = ["", f"### {table.title}", ""]
    if table.note:
        lines += [table.note, ""]
    header = ("`" + table.setting + "`", *table.columns)
    lines += ["| " + " | ".join(header) + " |", "|" + "---:|" * len(header)]
    for value, measures in table.rows:
        shown = _number(value, 2)
        if abs(value - table.default) < 1e-9:
            shown = f"**{shown}**"
        lines.append("| " + " | ".join((shown, *(_number(m) for m in measures))) + " |")
    return lines


def _method(results: Sequence[SeasonResult]) -> list[str]:
    checks = "; ".join(
        f"{r.label[:7]}: {_number(r.look_ahead.same_gameweek)} with the points of its own "
        f"Gameweek, {_number(r.look_ahead.next_gameweek)} with the next one's "
        f"({r.look_ahead.rows} rows)"
        for r in results
    )
    return [
        "- Walk-forward: the forecast at a Gameweek's deadline (its first kickoff minus 90 "
        "minutes) reads only that Gameweek's Footballer list, the `ep_next` recorded for the "
        "Gameweek before, the stats of finished Gameweeks, results over before the deadline, "
        "the fixture schedule and last season's totals.",
        "- `ep_next` is a week old. The history's `xP` column for a Gameweek was recorded once "
        "that Gameweek was under way or over and moves with its points, so it is no forecast "
        "of it. Rank correlation of the recorded value, over Footballers who played "
        f"{REGULAR_MINUTES} minutes or more: {checks}. Each deadline therefore reads the value "
        "recorded for the Gameweek before, per fixture, which was public by then. It is "
        "staler than the `ep_next` FPL showed at the deadline (older news, and the fixture "
        "before), so the live `ep_next` and the live Baseline are likely to do somewhat "
        "better than here.",
        "- Scored: Footballers listed at the deadline who played at least one minute in the "
        "window. MAE pools every Footballer-window; rank correlation is Spearman's per deadline, "
        "averaged over deadlines. Points buckets are by actual points.",
        f"- Picks: each predictor's {TOP_PICKS} highest-rated Footballers at a deadline, "
        "whether or not they went on to play, by their actual points over the window, averaged "
        f"over deadlines. The {CONTENDERS} contenders are the highest by the mean of every "
        "predictor's forecast.",
        "- `ep_next` is vaastav's `xP` column (FPL's expected points). For later Gameweeks it "
        "is repeated per club fixture; the last-5 average likewise.",
        "- Limits of the history: no FPL news (status, chance of playing) per Gameweek, so the "
        "Core model and the Baseline see none, beyond what a week-old `ep_next` carries.",
        "- The history has only the final fixture list, so a deadline's forecast sees later "
        "postponements and the blank and double Gameweeks they made, which nobody knew then. "
        "This can make the Core model, the Baseline and the last-5 average look better than "
        "they would have live, mostly over the longer horizons.",
    ]


def _name(predictor: str) -> str:
    return f"`{predictor}`" if predictor == EP_NEXT else predictor


def _number(value: float | None, digits: int = 3) -> str:
    if value is None:
        return "n/a"
    return str(value) if isinstance(value, int) else f"{value:.{digits}f}"
