"""football-data.co.uk (ticket 46): the current season's Premier League results CSV.

Read once a day through its own ``PoliteClient`` (a different host, so its own 1 request a
second; the same generic User-Agent, backoff and no retry on 403). The CSV is parsed in memory
into ``FootballDataMatch`` rows: date, clubs, full-time score, closing 1X2 and over/under 2.5
odds and, from 2026/27, match xG. Every other column is ignored, and nothing raw is ever stored.

Fail-soft: optional columns (odds, xG) that are missing or unreadable are ``None``, and a row
that cannot be read at all is skipped. Only a file without the columns every row needs (date,
clubs, score) is ``FootballDataBadData``.
"""

import csv
import io
import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time

from fplbot.clock import UK_ZONE
from fplbot.sources.limiter import Priority
from fplbot.sources.polite import PoliteClient, Politeness, SourceError

log = logging.getLogger(__name__)

PREMIER_LEAGUE = "E0"
# A row without a kickoff time is taken to kick off at 15:00 UK.
_DEFAULT_KICKOFF = time(15, 0)

# Closing prices, best first: Pinnacle, the market average, Bet365.
_CLOSING_1X2 = (
    ("PSCH", "PSCD", "PSCA"),
    ("AvgCH", "AvgCD", "AvgCA"),
    ("B365CH", "B365CD", "B365CA"),
)
_CLOSING_OVER_UNDER = (
    ("PC>2.5", "PC<2.5"),
    ("AvgC>2.5", "AvgC<2.5"),
    ("B365C>2.5", "B365C<2.5"),
)
_MATCH_XG = ("HxG", "AxG")
_SCORE_COLUMNS = (("FTHG", "FTAG"), ("HG", "AG"))

# football-data.co.uk names that differ from FPL's club names (both normalised).
_FPL_NAME_OF = {
    "manunited": "manutd",
    "tottenham": "spurs",
    "sheffieldunited": "sheffieldutd",
    "nottmforest": "nottmforest",
    "nottinghamforest": "nottmforest",
    "coventry": "coventrycity",
    "hull": "hullcity",
    "ipswich": "ipswichtown",
}


class FootballDataError(SourceError):
    code = "ODDS-ERROR"


class FootballDataBlocked(FootballDataError):
    """403: never retried. Not urgent: the last ratings stay in use, as for any outage."""

    code = "ODDS-403"


class FootballDataDown(FootballDataError):
    code = "ODDS-DOWN"


class FootballDataUnexpectedStatus(FootballDataError):
    """Any other status, including a 404 (no file for the season)."""

    code = "ODDS-HTTP"


class FootballDataBadData(FootballDataError):
    code = "ODDS-BAD-DATA"


FOOTBALL_DATA_POLITENESS = Politeness(
    accept="text/csv, text/plain, */*",
    blocked=FootballDataBlocked,
    down=FootballDataDown,
    unexpected=FootballDataUnexpectedStatus,
)


@dataclass(frozen=True)
class FootballDataMatch:
    """One played match. Pairs are (home, away); odds are decimal prices."""

    kickoff: datetime
    home: str
    away: str
    goals: tuple[int, int] | None
    closing_odds: tuple[float, float, float] | None  # home win, draw, away win
    closing_over_under: tuple[float, float] | None  # over 2.5, under 2.5
    match_xg: tuple[float, float] | None


def season_path(season: str, league: str = PREMIER_LEAGUE) -> str:
    """The CSV of a season such as ``"2026-27"``: ``mmz4281/2627/E0.csv``."""
    return f"mmz4281/{season[2:4]}{season[5:7]}/{league}.csv"


class FootballDataSource:
    def __init__(self, client: PoliteClient) -> None:
        self._client = client

    async def season_matches(
        self, season: str, priority: Priority = Priority.ROUTINE
    ) -> list[FootballDataMatch]:
        """The played matches of ``season``. Raises ``FootballDataError``."""
        response = await self._client.get(season_path(season), priority)
        if response is None:
            raise FootballDataUnexpectedStatus(404)
        return matches_in(response.body)


def matches_in(body: bytes) -> list[FootballDataMatch]:
    """The matches of a season CSV (see the module docstring for what is optional)."""
    try:
        text = body.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = body.decode("latin-1")  # older files
    reader = csv.DictReader(io.StringIO(text))
    columns = set(reader.fieldnames or ())
    score = next((pair for pair in _SCORE_COLUMNS if set(pair) <= columns), None)
    if score is None or not {"Date", "HomeTeam", "AwayTeam"} <= columns:
        raise FootballDataBadData
    matches: list[FootballDataMatch] = []
    skipped = 0
    for row in reader:
        if not (row.get("HomeTeam") or "").strip():
            continue  # trailing blank lines
        match = _match_in(row, score)
        if match is None:
            skipped += 1
        else:
            matches.append(match)
    if skipped:
        log.info("football-data: %d unreadable rows skipped", skipped)
    return matches


def club_id_of(name: str, clubs: Mapping[str, int]) -> int | None:
    """The FPL club id for a football-data.co.uk club name, given FPL's ``{name: id}``."""
    by_name = {_normalised(fpl_name): club for fpl_name, club in clubs.items()}
    key = _normalised(name)
    return by_name.get(key, by_name.get(_FPL_NAME_OF.get(key, key)))


def _match_in(row: Mapping[str, str | None], score: tuple[str, str]) -> FootballDataMatch | None:
    kickoff = _kickoff(row.get("Date"), row.get("Time"))
    home, away = (row.get("HomeTeam") or "").strip(), (row.get("AwayTeam") or "").strip()
    if kickoff is None or not home or not away:
        return None
    goals = _numbers(row, score, int)
    return FootballDataMatch(
        kickoff=kickoff,
        home=home,
        away=away,
        goals=(goals[0], goals[1]) if goals else None,
        closing_odds=_closing_odds(row),
        closing_over_under=_closing_over_under(row),
        match_xg=_pair(_numbers(row, _MATCH_XG, float)),
    )


def _kickoff(day: str | None, at: str | None) -> datetime | None:
    try:
        played_on = _date(day or "")
        kickoff = time.fromisoformat(at.strip()) if at and at.strip() else _DEFAULT_KICKOFF
    except ValueError:
        return None
    return datetime.combine(played_on, kickoff, UK_ZONE)


def _date(value: str) -> date:
    """``dd/mm/yyyy`` (current files) or ``dd/mm/yy`` (older ones)."""
    parts = value.strip().split("/")
    if len(parts) != 3:
        raise ValueError(value)
    day, month, year = (int(part) for part in parts)
    return date(year + 2000 if year < 100 else year, month, day)


def _closing_odds(row: Mapping[str, str | None]) -> tuple[float, float, float] | None:
    for columns in _CLOSING_1X2:
        if (prices := _prices(row, columns)) is not None:
            return prices[0], prices[1], prices[2]
    return None


def _closing_over_under(row: Mapping[str, str | None]) -> tuple[float, float] | None:
    for columns in _CLOSING_OVER_UNDER:
        if (prices := _prices(row, columns)) is not None:
            return prices[0], prices[1]
    return None


def _prices(row: Mapping[str, str | None], columns: Sequence[str]) -> tuple[float, ...] | None:
    prices = _numbers(row, columns, float)
    return prices if prices is not None and all(price > 1.0 for price in prices) else None


def _numbers[N: (int, float)](
    row: Mapping[str, str | None], columns: Sequence[str], kind: type[N]
) -> tuple[N, ...] | None:
    try:
        return tuple(kind((row.get(column) or "").strip()) for column in columns)
    except ValueError:
        return None


def _pair(values: tuple[float, ...] | None) -> tuple[float, float] | None:
    return (values[0], values[1]) if values is not None and len(values) == 2 else None


def _normalised(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())
