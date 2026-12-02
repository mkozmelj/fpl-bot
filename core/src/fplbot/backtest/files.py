"""The backtest's local cache: which files a run needs, where they live, and fetching the missing
ones. The cache is git-ignored (``.backtest-cache/``) and its CSVs are never committed: the data
belongs to FPL, Understat and football-data.co.uk.

Downloads are sequential, at most one a second, with the same generic User-Agent as the FPL
client and no retries: a failed download stops the run with a message, and the next run fetches
only what is still missing.
"""

import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

import httpx

from fplbot.sources.fpl.client import USER_AGENT

DEFAULT_CACHE_DIR = Path(".backtest-cache")
VAASTAV_BASE = "https://raw.githubusercontent.com/vaastav/Fantasy-Premier-League/master/data"
FOOTBALL_DATA_BASE = "https://www.football-data.co.uk/mmz4281"
DOWNLOAD_INTERVAL_SECONDS = 1.0

type Fetch = Callable[[str], bytes]


class MissingFiles(Exception):
    """The cache lacks files and the run may not download them."""

    def __init__(self, paths: Sequence[Path]) -> None:
        super().__init__(", ".join(str(p) for p in paths))
        self.paths = tuple(paths)


@dataclass(frozen=True)
class CacheFile:
    url: str
    path: Path  # relative to the cache directory


def previous_season(season: str) -> str:
    """ "2024-25" -> "2023-24"."""
    start = int(season[:4]) - 1
    return f"{start}-{str(start + 1)[2:]}"


def football_data_code(season: str) -> str:
    """ "2024-25" -> "2425", football-data.co.uk's season folder."""
    return f"{season[2:4]}{season[5:7]}"


def vaastav_path(season: str, name: str) -> Path:
    return Path("vaastav", season, name)


def football_data_path(season: str) -> Path:
    return Path("football-data", football_data_code(season), "E0.csv")


def season_files(season: str) -> list[CacheFile]:
    """Everything one season's walk-forward reads: the per-Gameweek history, the season's
    Footballers, clubs and fixtures, last season's totals (the priors) and the results CSV."""
    vaastav = [
        (season, "gws/merged_gw.csv"),
        (season, "players_raw.csv"),
        (season, "teams.csv"),
        (season, "fixtures.csv"),
        (previous_season(season), "players_raw.csv"),
    ]
    files = [CacheFile(f"{VAASTAV_BASE}/{s}/{name}", vaastav_path(s, name)) for s, name in vaastav]
    code = football_data_code(season)
    files.append(CacheFile(f"{FOOTBALL_DATA_BASE}/{code}/E0.csv", football_data_path(season)))
    return files


def ensure(
    cache: Path,
    seasons: Iterable[str],
    *,
    offline: bool,
    fetch: Fetch | None = None,
) -> list[Path]:
    """Make sure every file the seasons need is in ``cache``; return the paths downloaded."""
    wanted = list({f.path: f for s in seasons for f in season_files(s)}.values())
    missing = [f for f in wanted if not (cache / f.path).is_file()]
    if not missing:
        return []
    if offline:
        raise MissingFiles([cache / f.path for f in missing])
    get = fetch or PoliteDownloader()
    downloaded: list[Path] = []
    for file in missing:
        body = get(file.url)
        target = cache / file.path
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(target.name + ".part")
        partial.write_bytes(body)
        partial.replace(target)
        downloaded.append(target)
    return downloaded


class PoliteDownloader:
    """Plain HTTPS GETs, at most one a second, with a generic User-Agent."""

    def __init__(self) -> None:
        self._last: float | None = None

    def __call__(self, url: str) -> bytes:
        if self._last is not None:
            time.sleep(max(0.0, self._last + DOWNLOAD_INTERVAL_SECONDS - time.monotonic()))
        try:
            response = httpx.get(
                url, headers={"User-Agent": USER_AGENT}, timeout=60.0, follow_redirects=True
            )
        finally:
            self._last = time.monotonic()
        response.raise_for_status()
        return response.content
