"""One finished season as the backtest reads it, and what was public before a Gameweek's
deadline.

``load_season`` parses the cached files into a ``Season``: the whole season with hindsight.
``view_before`` cuts it down to a ``SeasonView``, the only thing predictions ever see:

- the Footballers listed at the deadline (club, position, and as ``ep_next`` FPL's expected
  points recorded for the Gameweek before, per fixture: see below);
- the fixture schedule, without scores (the history has only the final list, so later
  postponements and doubles show: the one thing in a view that was not public then);
- the per-Gameweek stats of finished Gameweeks only (before the predicted one);
- each club's FPL expected goals per finished Gameweek;
- the football-data.co.uk results (score, closing odds, match xG) of matches over before the
  deadline;
- last season's totals (the priors).

vaastav's files (https://github.com/vaastav/Fantasy-Premier-League, ``data/<season>/``):
``gws/merged_gw.csv`` has one row per Footballer per fixture, with FPL's expected points for
that Gameweek as ``xP``. That column was recorded once the Gameweek was under way or over and
moves with the Gameweek's own points (``recorded_ep_next_check`` in ``evaluate.py`` measures
it; vaastav's README warns of the look-ahead), so a deadline's view never reads its own
Gameweek's ``xP``: it reads the Gameweek before's, which was public by then. ``players_raw.csv``
the season's Footballers and totals (``code`` is FPL's stable ID across seasons); ``teams.csv``
and ``fixtures.csv`` the clubs and schedule. The football-data.co.uk CSV is parsed by ticket
46's ``sources.football_data.matches_in``.
"""

import csv
import io
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fplbot.backtest.files import football_data_path, vaastav_path
from fplbot.prediction.scoring import Position
from fplbot.prediction.snapshot import FixtureIn, FootballerIn, GameweekStatsIn, PriorIn
from fplbot.sources.football_data import (
    FootballDataBadData,
    FootballDataMatch,
    club_id_of,
    matches_in,
)
from fplbot.store.seasons import previous_season

DEADLINE_BEFORE_KICKOFF = timedelta(minutes=90)  # FPL's deadline before a Gameweek's first match
MATCH_OVER_AFTER = timedelta(hours=2, minutes=30)  # a result is public this long after kickoff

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
class Season:
    season: str  # "2024-25"
    last_gameweek: int
    clubs: Mapping[int, str]  # FPL's club names, by club ID
    positions: Mapping[int, Position]  # by Footballer ID
    fixtures: tuple[FixtureIn, ...]
    history: tuple[HistoryRow, ...]
    matches: tuple[FootballDataMatch, ...]  # football-data.co.uk, in kickoff order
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
    clubs: Mapping[int, str]  # FPL's club names, by club ID
    footballers: tuple[FootballerIn, ...]
    fixtures: tuple[FixtureIn, ...]  # the schedule, no scores
    stats: tuple[GameweekStatsIn, ...]  # Gameweeks before ``gameweek`` only
    # FPL expected goals summed over a club's Footballers, by (Gameweek, club), before ``gameweek``
    club_expected_goals: Mapping[tuple[int, int], float]
    matches: tuple[FootballDataMatch, ...]  # over before the deadline
    priors: Mapping[int, PriorIn]


def view_before(season: Season, gameweek: int) -> SeasonView:
    deadline = season.deadline(gameweek)
    clubs: dict[int, int] = {}
    ep_next: dict[int, float] = {}
    club_xg: defaultdict[tuple[int, int], float] = defaultdict(float)
    for row in sorted(season.history, key=lambda r: r.gameweek):
        if row.gameweek <= gameweek:
            clubs[row.footballer_id] = row.club_id  # listed by then, at his latest club
        if row.gameweek == gameweek - 1 and row.ep_next is not None:
            # Per fixture: he may have had two fixtures then and one now, or the other way round
            ep_next[row.footballer_id] = row.ep_next / max(
                1, season.club_fixtures(row.club_id, row.gameweek)
            )
        if row.gameweek < gameweek and row.stats.expected_goals is not None:
            club_xg[row.gameweek, row.club_id] += row.stats.expected_goals
    if not any(ep_next.values()):
        # vaastav writes xP 0.0 for everyone in Gameweeks it failed to record (most of 2025/26):
        # that is a missing ep_next, not FPL expecting nothing. Gameweek 1 has none before it.
        ep_next = {}
    footballers = tuple(
        FootballerIn(
            id=footballer_id,
            club_id=club_id,
            position=season.positions[footballer_id],
            ep_next=_for_gameweek(
                ep_next.get(footballer_id), season.club_fixtures(club_id, gameweek)
            ),
        )
        for footballer_id, club_id in sorted(clubs.items())
    )
    return SeasonView(
        season=season.season,
        gameweek=gameweek,
        deadline=deadline,
        last_gameweek=season.last_gameweek,
        clubs=season.clubs,
        footballers=footballers,
        fixtures=season.fixtures,
        stats=tuple(r.stats for r in season.history if r.gameweek < gameweek),
        club_expected_goals=dict(club_xg),
        matches=tuple(m for m in season.matches if m.kickoff + MATCH_OVER_AFTER <= deadline),
        priors=season.priors,
    )


def _for_gameweek(per_fixture: float | None, fixtures: int) -> float | None:
    return None if per_fixture is None else per_fixture * fixtures


# --- Loading the cached files ---


def load_season(cache: Path, season: str) -> Season:
    teams = _read(cache / vaastav_path(season, "teams.csv"))
    clubs = {_int(row, "id"): _text(row, "name", "teams.csv") for row in teams}
    club_ids = {name.lower(): club for club, name in clubs.items()}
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
        clubs=clubs,
        positions=positions,
        fixtures=fixtures,
        history=history,
        matches=_matches(cache / football_data_path(season), clubs, season),
        priors=priors_from(players, previous),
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
    seen: set[tuple[int, int, str | None]] = set()
    for row in rows:
        footballer_id = _int(row, "element")
        if footballer_id not in positions:
            continue  # an Assistant Manager (2024/25), not a Footballer
        gameweek = _int(row, "GW") if row.get("GW") else _int(row, "round")
        fixture = (footballer_id, gameweek, row.get("fixture"))
        if fixture in seen:
            continue  # vaastav's 2025/26 file repeats a few rows; a fixture counts once
        seen.add(fixture)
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


def priors_from(
    players: Iterable[Mapping[str, str]], previous: Iterable[Mapping[str, str]]
) -> dict[int, PriorIn]:
    """Last season's totals (``players_raw.csv`` rows) by this season's Footballer ID, matched on
    FPL's stable ``code``. ``players`` needs only ``id`` and ``code``."""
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


def _matches(path: Path, clubs: Mapping[int, str], season: str) -> tuple[FootballDataMatch, ...]:
    if not path.is_file():
        raise SeasonDataError(f"{path} is missing")
    try:
        matches = matches_in(path.read_bytes())
    except FootballDataBadData as error:
        raise SeasonDataError(f"{path} lacks the date, club or score columns") from error
    ids = {name: club for club, name in clubs.items()}
    unknown = sorted(
        {name for m in matches for name in (m.home, m.away) if club_id_of(name, ids) is None}
    )
    if unknown:  # the ratings would quietly lose these matches
        raise SeasonDataError(
            f"{season} football-data.co.uk clubs match no FPL club: {', '.join(unknown)} "
            "(add them to the alias table in sources/football_data.py)"
        )
    return tuple(sorted(matches, key=lambda m: m.kickoff))
