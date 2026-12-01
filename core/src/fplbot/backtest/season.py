"""One finished season as the backtest reads it, and what was public before a Gameweek's
deadline.

``load_season`` parses the cached files into a ``Season``: the whole season with hindsight.
``view_before`` cuts it down to a ``SeasonView``, the only thing predictions ever see:

- the Footballers listed at the deadline (club, position, FPL's ``ep_next`` for the Gameweek);
- the fixture schedule, without scores;
- the per-Gameweek stats of finished Gameweeks only (before the predicted one);
- the football-data.co.uk results of matches over before the deadline;
- last season's totals (the priors).

vaastav's files (https://github.com/vaastav/Fantasy-Premier-League, ``data/<season>/``):
``gws/merged_gw.csv`` has one row per Footballer per fixture, with FPL's expected points for
that Gameweek as ``xP``; ``players_raw.csv`` the season's Footballers and totals (``code`` is
FPL's stable ID across seasons); ``teams.csv`` and ``fixtures.csv`` the clubs and schedule.
"""

import csv
import io
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from fplbot.backtest.files import football_data_path, previous_season, vaastav_path
from fplbot.prediction.scoring import Position
from fplbot.prediction.snapshot import FixtureIn, FootballerIn, GameweekStatsIn, PriorIn

DEADLINE_BEFORE_KICKOFF = timedelta(minutes=90)  # FPL's deadline before a Gameweek's first match
MATCH_OVER_AFTER = timedelta(hours=2, minutes=30)  # a result is public this long after kickoff
LATEST_KICKOFF = (22, 0)  # assumed UK kickoff for a result without a time: the latest plausible
UK = ZoneInfo("Europe/London")

_POSITIONS: Mapping[str, Position] = {
    "1": "GKP",
    "2": "DEF",
    "3": "MID",
    "4": "FWD",
    "GK": "GKP",
    "GKP": "GKP",
    "DEF": "DEF",
    "MID": "MID",
    "FWD": "FWD",
}
# football-data.co.uk club names that differ from FPL's ``teams.csv`` names.
FOOTBALL_DATA_ALIASES: Mapping[str, str] = {
    "man united": "man utd",
    "tottenham": "spurs",
    "nottingham forest": "nott'm forest",
    "sheffield united": "sheffield utd",
}
_SUMMED = (
    "total_points",
    "minutes",
    "starts",
    "goals_scored",
    "assists",
    "expected_goals",
    "expected_assists",
    "saves",
    "bonus",
    "defensive_contribution",
    "yellow_cards",
    "red_cards",
)


class SeasonDataError(Exception):
    """A cached file is not in the shape the backtest expects."""


@dataclass(frozen=True)
class HistoryRow:
    """One Footballer's Gameweek in the history, his fixtures summed."""

    footballer_id: int
    gameweek: int
    club_id: int
    ep_next: float | None  # FPL's expected points for this Gameweek: public before its deadline
    stats: GameweekStatsIn  # the outcome: public only once the Gameweek is over


@dataclass(frozen=True)
class MatchResult:
    """A football-data.co.uk result. ``columns`` is the rest of the row (closing odds, and match
    xG from 2026/27) for the team-ratings fit; it is held in memory only, never stored."""

    kickoff: datetime  # UTC
    home_club_id: int
    away_club_id: int
    home_goals: int
    away_goals: int
    columns: Mapping[str, str]


@dataclass(frozen=True)
class Season:
    season: str  # "2024-25"
    last_gameweek: int
    positions: Mapping[int, Position]  # by Footballer ID
    fixtures: tuple[FixtureIn, ...]
    history: tuple[HistoryRow, ...]
    matches: tuple[MatchResult, ...]
    priors: Mapping[int, PriorIn]  # last season's totals, by this season's Footballer ID

    def deadline(self, gameweek: int) -> datetime:
        kickoffs = [
            f.kickoff for f in self.fixtures if f.gameweek == gameweek and f.kickoff is not None
        ]
        if not kickoffs:
            raise SeasonDataError(f"{self.season}: Gameweek {gameweek} has no kickoff times")
        return min(kickoffs) - DEADLINE_BEFORE_KICKOFF

    _outcomes: dict[tuple[int, int], GameweekStatsIn] = field(init=False, repr=False, compare=False)
    _club_fixtures: dict[tuple[int, int], int] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        outcomes = {(r.footballer_id, r.gameweek): r.stats for r in self.history}
        counts: defaultdict[tuple[int, int], int] = defaultdict(int)
        for f in self.fixtures:
            counts[f.home_club_id, f.gameweek] += 1
            counts[f.away_club_id, f.gameweek] += 1
        object.__setattr__(self, "_outcomes", outcomes)
        object.__setattr__(self, "_club_fixtures", dict(counts))

    def outcome(self, footballer_id: int, gameweek: int) -> GameweekStatsIn | None:
        """What a Footballer did in a Gameweek (None: no fixture, or not listed yet)."""
        return self._outcomes.get((footballer_id, gameweek))

    def club_fixtures(self, club_id: int, gameweek: int) -> int:
        return self._club_fixtures.get((club_id, gameweek), 0)


@dataclass(frozen=True)
class SeasonView:
    """What was public before one Gameweek's deadline: all a prediction may read."""

    season: str
    gameweek: int  # the Gameweek predicted first
    deadline: datetime
    last_gameweek: int
    footballers: tuple[FootballerIn, ...]
    fixtures: tuple[FixtureIn, ...]  # the schedule, no scores
    stats: tuple[GameweekStatsIn, ...]  # Gameweeks before ``gameweek`` only
    matches: tuple[MatchResult, ...]  # over before the deadline
    priors: Mapping[int, PriorIn]


def view_before(season: Season, gameweek: int) -> SeasonView:
    deadline = season.deadline(gameweek)
    clubs: dict[int, int] = {}
    ep_next: dict[int, float | None] = {}
    for row in sorted(season.history, key=lambda r: r.gameweek):
        if row.gameweek <= gameweek:
            clubs[row.footballer_id] = row.club_id  # listed by then, at his latest club
        if row.gameweek == gameweek:
            ep_next[row.footballer_id] = row.ep_next
    footballers = tuple(
        FootballerIn(
            id=footballer_id,
            club_id=club_id,
            position=season.positions[footballer_id],
            ep_next=ep_next.get(footballer_id),
        )
        for footballer_id, club_id in sorted(clubs.items())
    )
    return SeasonView(
        season=season.season,
        gameweek=gameweek,
        deadline=deadline,
        last_gameweek=season.last_gameweek,
        footballers=footballers,
        fixtures=season.fixtures,
        stats=tuple(r.stats for r in season.history if r.gameweek < gameweek),
        matches=tuple(m for m in season.matches if m.kickoff + MATCH_OVER_AFTER <= deadline),
        priors=season.priors,
    )


# --- Loading the cached files ---


def load_season(cache: Path, season: str) -> Season:
    teams = _read(cache / vaastav_path(season, "teams.csv"))
    club_ids = {_text(row, "name", "teams.csv").lower(): _int(row, "id") for row in teams}
    players = _read(cache / vaastav_path(season, "players_raw.csv"))
    positions: dict[int, Position] = {
        _int(row, "id"): _POSITIONS[row["element_type"]]
        for row in players
        if row.get("element_type") in _POSITIONS
    }
    fixtures = _fixtures(_read(cache / vaastav_path(season, "fixtures.csv")))
    if not fixtures:
        raise SeasonDataError(f"{season}: fixtures.csv has no scheduled fixtures")
    history = _history(
        _read(cache / vaastav_path(season, "gws/merged_gw.csv")), club_ids, positions
    )
    previous = _read(cache / vaastav_path(previous_season(season), "players_raw.csv"))
    return Season(
        season=season,
        last_gameweek=max(f.gameweek for f in fixtures),
        positions=positions,
        fixtures=fixtures,
        history=history,
        matches=_matches(_read(cache / football_data_path(season)), club_ids, season),
        priors=_priors(players, previous),
    )


def _read(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        raise SeasonDataError(f"{path} is missing")
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")  # older football-data.co.uk files
    return [
        {key.strip(): (value or "").strip() for key, value in row.items() if key is not None}
        for row in csv.DictReader(io.StringIO(text))
    ]


def _text(row: Mapping[str, str], column: str, where: str) -> str:
    value = row.get(column)
    if not value:
        raise SeasonDataError(f"{where}: column {column!r} is missing or empty")
    return value


def _int(row: Mapping[str, str], column: str) -> int:
    return int(float(_text(row, column, "row")))


def _optional(row: Mapping[str, str], column: str) -> float | None:
    value = row.get(column)
    return float(value) if value else None


def _utc(text: str) -> datetime:
    when = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return when if when.tzinfo is not None else when.replace(tzinfo=UTC)


def _fixtures(rows: Iterable[Mapping[str, str]]) -> tuple[FixtureIn, ...]:
    return tuple(
        sorted(
            (
                FixtureIn(
                    id=_int(row, "id"),
                    gameweek=_int(row, "event"),
                    home_club_id=_int(row, "team_h"),
                    away_club_id=_int(row, "team_a"),
                    kickoff=_utc(row["kickoff_time"]) if row.get("kickoff_time") else None,
                )
                for row in rows
                if row.get("event")
            ),
            key=lambda f: (f.gameweek, f.id),
        )
    )


def _history(
    rows: Iterable[Mapping[str, str]],
    club_ids: Mapping[str, int],
    positions: Mapping[int, Position],
) -> tuple[HistoryRow, ...]:
    grouped: defaultdict[tuple[int, int], list[Mapping[str, str]]] = defaultdict(list)
    for row in rows:
        footballer_id = _int(row, "element")
        if footballer_id not in positions:
            continue  # an Assistant Manager (2024/25), not a Footballer
        gameweek = _int(row, "GW") if row.get("GW") else _int(row, "round")
        grouped[footballer_id, gameweek].append(row)
    history: list[HistoryRow] = []
    for (footballer_id, gameweek), fixtures in sorted(grouped.items()):
        team = _text(fixtures[-1], "team", "merged_gw.csv").lower()
        if team not in club_ids:
            raise SeasonDataError(f"merged_gw.csv: club {team!r} is not in teams.csv")
        totals: dict[str, float | None] = {}
        for column in _SUMMED:
            values = [_optional(r, column) for r in fixtures]
            totals[column] = None if None in values else sum(v or 0.0 for v in values)

        def whole(column: str, totals: Mapping[str, float | None] = totals) -> int | None:
            value = totals[column]
            return None if value is None else round(value)

        ep = next((v for r in fixtures if (v := _optional(r, "xP")) is not None), None)
        history.append(
            HistoryRow(
                footballer_id=footballer_id,
                gameweek=gameweek,
                club_id=club_ids[team],
                ep_next=ep,
                stats=GameweekStatsIn(
                    footballer_id=footballer_id,
                    gameweek=gameweek,
                    total_points=whole("total_points") or 0,
                    minutes=whole("minutes") or 0,
                    starts=whole("starts"),
                    goals_scored=whole("goals_scored"),
                    assists=whole("assists"),
                    expected_goals=totals["expected_goals"],
                    expected_assists=totals["expected_assists"],
                    saves=whole("saves"),
                    bonus=whole("bonus"),
                    defensive_contribution=whole("defensive_contribution"),
                    yellow_cards=whole("yellow_cards"),
                    red_cards=whole("red_cards"),
                ),
            )
        )
    return tuple(history)


def _priors(
    players: Iterable[Mapping[str, str]], previous: Iterable[Mapping[str, str]]
) -> dict[int, PriorIn]:
    by_code = {row["code"]: row for row in previous if row.get("code")}
    priors: dict[int, PriorIn] = {}
    for row in players:
        last = by_code.get(row.get("code", ""))
        if last is None or not last.get("minutes"):
            continue

        def whole(column: str, last: Mapping[str, str] = last) -> int | None:
            value = _optional(last, column)
            return None if value is None else int(value)

        priors[_int(row, "id")] = PriorIn(
            minutes=_int(last, "minutes"),
            starts=whole("starts"),
            goals_scored=whole("goals_scored"),
            assists=whole("assists"),
            expected_goals=_optional(last, "expected_goals"),
            expected_assists=_optional(last, "expected_assists"),
            saves=whole("saves"),
            bonus=whole("bonus"),
            defensive_contribution=whole("defensive_contribution"),
            yellow_cards=whole("yellow_cards"),
            red_cards=whole("red_cards"),
        )
    return priors


def _matches(
    rows: Iterable[Mapping[str, str]], club_ids: Mapping[str, int], season: str
) -> tuple[MatchResult, ...]:
    matches: list[MatchResult] = []
    for row in rows:
        if not row.get("HomeTeam") or not row.get("FTHG") or not row.get("FTAG"):
            continue  # a blank line, or not played
        home, away = (_club(row[side], club_ids, season) for side in ("HomeTeam", "AwayTeam"))
        matches.append(
            MatchResult(
                kickoff=_kickoff(row),
                home_club_id=home,
                away_club_id=away,
                home_goals=_int(row, "FTHG"),
                away_goals=_int(row, "FTAG"),
                columns=dict(row),
            )
        )
    return tuple(sorted(matches, key=lambda m: m.kickoff))


def _club(name: str, club_ids: Mapping[str, int], season: str) -> int:
    key = FOOTBALL_DATA_ALIASES.get(name.lower(), name.lower())
    if key not in club_ids:
        raise SeasonDataError(
            f"{season} football-data.co.uk club {name!r} matches no FPL club: "
            "add it to FOOTBALL_DATA_ALIASES"
        )
    return club_ids[key]


def _kickoff(row: Mapping[str, str]) -> datetime:
    date = _text(row, "Date", "E0.csv")
    day = datetime.strptime(date, "%d/%m/%Y" if len(date) > 8 else "%d/%m/%y")
    if row.get("Time"):
        hour, minute = (int(part) for part in row["Time"].split(":"))
    else:
        hour, minute = LATEST_KICKOFF
    return day.replace(hour=hour, minute=minute, tzinfo=UK).astimezone(UTC)
