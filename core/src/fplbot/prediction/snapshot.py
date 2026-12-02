"""What the xP model reads: one season's data snapshot, plus Scout overrides. Plain values only.

Jobs build a ``Snapshot`` from the store and the in-memory ``bootstrap-static`` (ticket 49); the
backtest builds one per Gameweek from downloaded history (ticket 48). Nothing here reads a
database, a clock or the network. Fields that FPL may omit are ``None``, never 0.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime

from fplbot.prediction.scoring import Position, ScoringRules


@dataclass(frozen=True)
class FootballerIn:
    """A Footballer as ``bootstrap-static`` shows him when the snapshot is taken."""

    id: int
    club_id: int
    position: Position
    status: str = "a"  # FPL's flag: a(vailable), d(oubtful), i(njured), s(uspended), u, n
    chance_of_playing_this_round: int | None = None  # percent
    chance_of_playing_next_round: int | None = None  # percent
    ep_next: float | None = None  # FPL's own expected points for the next Gameweek


@dataclass(frozen=True)
class FixtureIn:
    """A Premier League fixture with a Gameweek, finished or not. ``*_expected_goals`` are the
    goals each side is expected to score (ticket 46's team ratings); ``None`` falls back to the
    league average. Past fixtures count each club's matches per Gameweek and set its usual
    expected goals, so give them where known."""

    id: int
    gameweek: int
    home_club_id: int
    away_club_id: int
    kickoff: datetime | None = None
    home_expected_goals: float | None = None
    away_expected_goals: float | None = None


@dataclass(frozen=True)
class GameweekStatsIn:
    """A Footballer's totals over one finished Gameweek (``event/{gw}/live``), every fixture
    summed. A Footballer without a row played no minutes that Gameweek."""

    footballer_id: int
    gameweek: int
    total_points: int
    minutes: int
    starts: int | None = None
    goals_scored: int | None = None
    assists: int | None = None
    expected_goals: float | None = None
    expected_assists: float | None = None
    saves: int | None = None
    bonus: int | None = None
    defensive_contribution: int | None = None  # CBIT/CBIRT actions, 2025/26 on
    yellow_cards: int | None = None
    red_cards: int | None = None


@dataclass(frozen=True)
class PriorIn:
    """A Footballer's previous-season totals (``element-summary`` ``history_past``, matched by
    FPL's stable ``code``, ticket 45). The model turns them into per-90 priors."""

    minutes: int
    starts: int | None = None
    goals_scored: int | None = None
    assists: int | None = None
    expected_goals: float | None = None
    expected_assists: float | None = None
    saves: int | None = None
    bonus: int | None = None
    defensive_contribution: int | None = None
    yellow_cards: int | None = None
    red_cards: int | None = None


@dataclass(frozen=True)
class Snapshot:
    """Everything one model run reads. ``next_gameweek`` is the first Gameweek predicted (the
    coming deadline's); stats from it or later are ignored, so a snapshot can't leak results."""

    season: str
    next_gameweek: int
    scoring: ScoringRules
    footballers: tuple[FootballerIn, ...]
    fixtures: tuple[FixtureIn, ...]
    stats: tuple[GameweekStatsIn, ...] = ()
    priors: Mapping[int, PriorIn] = field(default_factory=dict[int, PriorIn])  # by Footballer ID
    last_gameweek: int = 38

    def recorded_gameweeks(self, count: int) -> list[int]:
        """The latest ``count`` Gameweeks before ``next_gameweek`` that have stats, newest first.
        A Gameweek without a single row is still being played or not read yet: it says nothing
        about anyone."""
        recorded = {row.gameweek for row in self.stats if row.gameweek < self.next_gameweek}
        return sorted(recorded, reverse=True)[:count]


@dataclass(frozen=True)
class Override:
    """A Scout override (regex, Claude, or a Member's note): it replaces the model's start
    probability and/or minutes if started for one Footballer, in one Gameweek or (``gameweek``
    ``None``) the whole horizon. Later overrides in the sequence win, field by field."""

    footballer_id: int
    gameweek: int | None = None
    start_probability: float | None = None  # 0 to 1
    minutes_if_started: float | None = None  # 0 to 90
