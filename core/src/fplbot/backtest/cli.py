"""`python -m fplbot backtest`: needs no secrets, no database and no bot configuration.

    python -m fplbot backtest [--cache-dir DIR] [--report FILE] [--offline] [--tune]

Downloads what the cache lacks (vaastav history, football-data.co.uk CSVs), walks 2024/25 (the
tuning season) and 2025/26 (the untouched check) forward, and writes the Markdown report
(default ``<cache-dir>/report.md``). ``--offline`` never downloads; ``--tune`` adds the xP and
team-strength settings grid on 2024/25 (several minutes on the real seasons).
"""

import argparse
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import httpx

from fplbot.backtest.advice_grid import GridTable, advice_grid
from fplbot.backtest.files import DEFAULT_CACHE_DIR, Fetch, MissingFiles, ensure
from fplbot.backtest.ratings import FITTED_RATINGS, TeamRatings
from fplbot.backtest.report import SeasonResult, render, season_result
from fplbot.backtest.season import SeasonDataError, load_season
from fplbot.backtest.tune import TuningRow, tune
from fplbot.backtest.walk import walk_forward

TUNING_SEASON = "2024-25"
CHECK_SEASON = "2025-26"
SEASONS = ((TUNING_SEASON, "tuning season"), (CHECK_SEASON, "check season"))


def main(
    argv: Sequence[str],
    *,
    fetch: Fetch | None = None,
    ratings: TeamRatings = FITTED_RATINGS,
) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m fplbot backtest",
        description="Score the Core xP model against ep_next on 2024/25 and 2025/26.",
    )
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR)
    parser.add_argument("--report", type=Path, help="default: <cache-dir>/report.md")
    parser.add_argument("--offline", action="store_true", help="never download")
    parser.add_argument("--tune", action="store_true", help="add the settings grid (2024/25 only)")
    args = parser.parse_args(argv)
    cache: Path = args.cache_dir
    out: Path = args.report or cache / "report.md"
    try:
        for path in ensure(cache, (s for s, _ in SEASONS), offline=args.offline, fetch=fetch):
            _say(f"downloaded {path}")
        results: list[SeasonResult] = []
        grid: tuple[GridTable, ...] = ()
        tuning: tuple[TuningRow, ...] = ()
        for key, role in SEASONS:
            _say(f"walking {key} forward")
            season = load_season(cache, key)
            forecasts = walk_forward(season, ratings)
            results.append(season_result(season, role, forecasts))
            if key == TUNING_SEASON:
                grid = advice_grid(season, forecasts)
                if args.tune:
                    _say(f"tuning on {key}")
                    tuning = tune(season, ratings)
    except MissingFiles as missing:
        _say("missing from the cache (run without --offline to download):")
        for path in missing.paths:
            _say(f"  {path}")
        return 2
    except httpx.HTTPError as error:
        _say(f"download failed: {error}")
        return 1
    except SeasonDataError as error:
        _say(f"unexpected data: {error}")
        return 1
    text = render(results, grid, tuning, ratings=ratings.description, generated=datetime.now(UTC))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text)
    for result in results:
        _say(f"{result.label}: {'bar met' if result.bar_met else 'bar not met'}")
    _say(f"report: {out}")
    return 0


def _say(line: str) -> None:
    print(line, file=sys.stderr)
