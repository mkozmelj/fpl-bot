"""The data types ``FplSource`` returns: only the fields the bot uses, never a raw response."""

from dataclasses import dataclass
from datetime import datetime
from enum import Enum, StrEnum
from typing import Literal


class Lookup(Enum):
    """Why a lookup returned no data."""

    NOT_FOUND = "not_found"  # FPL answered 404: no such entry
    UNAVAILABLE = "unavailable"  # FPL could not be reached or answered something unusable


class LeagueKind(StrEnum):
    """How a Mini-league scores: classic (total points) or head-to-head."""

    CLASSIC = "classic"
    H2H = "h2h"


@dataclass(frozen=True)
class FplLeague:
    id: int
    kind: LeagueKind
    name: str
    # The team's rank in the league, as ``entry/{id}/`` reports it (None if absent).
    entry_rank: int | None = None


@dataclass(frozen=True)
class FplEntry:
    """An FPL team (``entry/{id}/``). The manager's name is for the "Is that you?" check only:
    never store it."""

    id: int
    team_name: str
    manager_first_name: str
    manager_last_name: str
    overall_rank: int | None
    # Private classic and head-to-head leagues (Mini-leagues), in FPL's order.
    mini_leagues: tuple[FplLeague, ...]


type Position = Literal["GKP", "DEF", "MID", "FWD"]


@dataclass(frozen=True)
class FplGameweek:
    id: int
    deadline: datetime
    finished: bool
    data_checked: bool
    # The Footballer most Managers captained; FPL gives it once the deadline has passed.
    most_captained: int | None = None


@dataclass(frozen=True)
class FplClub:
    id: int
    name: str
    short_name: str


@dataclass(frozen=True)
class FplFootballer:
    """A Footballer in ``bootstrap-static``. Only the reference fields up to ``now_cost`` and
    ``code`` are stored (``footballers``); the rest is the xP model's snapshot of FPL's view
    (ticket 45), read from the in-memory ``bootstrap-static`` at each run and never stored.
    Fields FPL leaves out are ``None``, never 0."""

    id: int  # FPL element id: only meaningful within one season
    web_name: str  # FPL's short display name
    first_name: str
    second_name: str
    club_id: int
    club: str  # the club's short name, e.g. "ARS" ("?" if FPL lists no such club)
    position: Position
    now_cost: int  # tenths of a million: 55 is £5.5m
    # FPL's stable Footballer code: the same across seasons, unlike ``id``.
    code: int | None = None
    status: str = "a"  # FPL's availability flag: a, d, i, s, u or n
    # FPL's percentages (0-100); None when FPL gives none (usually: no doubt about him).
    chance_of_playing_this_round: int | None = None
    chance_of_playing_next_round: int | None = None
    ep_next: float | None = None  # FPL's own expected points for the next Gameweek
    # Set-piece order within his club: 1 is first choice; None when he is not on the list.
    penalties_order: int | None = None
    direct_freekicks_order: int | None = None
    corners_and_indirect_freekicks_order: int | None = None
    # FPL's templated team news ("" when it has none), and its link to the source article.
    news: str = ""
    scout_news_link: str | None = None

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.second_name}".strip()


@dataclass(frozen=True)
class FplReference:
    """The slow-changing part of ``bootstrap-static``."""

    gameweeks: tuple[FplGameweek, ...]
    clubs: tuple[FplClub, ...]
    footballers: tuple[FplFootballer, ...]


@dataclass(frozen=True)
class FplFixture:
    id: int
    gameweek: int | None  # None while unscheduled (postponed)
    kickoff: datetime | None
    home_club_id: int
    away_club_id: int
    home_difficulty: int | None
    away_difficulty: int | None
    home_score: int | None
    away_score: int | None
    finished: bool


@dataclass(frozen=True)
class FplHistoryGameweek:
    """One Gameweek of a team's season. Money is in tenths of a million."""

    gameweek: int
    points: int
    total_points: int
    rank: int | None
    overall_rank: int | None
    bank: int
    value: int
    transfers: int
    transfers_cost: int
    points_on_bench: int
    chip: str | None  # e.g. "wildcard", "bboost", "3xc", "freehit"


@dataclass(frozen=True)
class FplHistory:
    gameweeks: tuple[FplHistoryGameweek, ...]


@dataclass(frozen=True)
class FplPick:
    footballer_id: int
    slot: int  # 1-11 the XI in formation order, 12-15 the bench in order
    multiplier: int
    is_captain: bool
    is_vice_captain: bool


@dataclass(frozen=True)
class FplPicks:
    gameweek: int
    active_chip: str | None
    picks: tuple[FplPick, ...]


# --- Mini-league standings and head-to-head matches (ticket 32) ----------------------------

STANDINGS_PAGE_SIZE = 50


@dataclass(frozen=True)
class FplStanding:
    """One row of a league table. ``points`` is the table's ranking figure: total FPL points in
    a classic league, league points (3 a win) in a head-to-head one. The manager's own name is
    never read: only the team's."""

    position: int  # 1-based place in FPL's order (rank_sort), unique even when ranks tie
    entry_id: int
    team_name: str
    rank: int
    last_rank: int | None  # None for a team new to the table
    points: int


@dataclass(frozen=True)
class FplStandings:
    league_name: str
    page: int
    has_next: bool
    rows: tuple[FplStanding, ...]


@dataclass(frozen=True)
class FplH2hMatch:
    entry_1: int | None  # None: a bye (FPL's "average" opponent)
    entry_1_name: str
    entry_2: int | None
    entry_2_name: str


# --- Per-Gameweek Footballer stats (ticket 33) ----------------------------------------------


@dataclass(frozen=True)
class FplLiveFootballer:
    """A Footballer's totals over a Gameweek's fixtures (``event/{gw}/live/``). Expected
    figures are FPL's decimal strings parsed to floats; fields FPL leaves out are ``None``.
    ``defensive_contribution`` is FPL's count of CBIT/CBIRT actions (2025/26 on), not points."""

    footballer_id: int
    total_points: int
    minutes: int
    starts: int | None
    goals_scored: int | None
    assists: int | None
    clean_sheets: int | None
    goals_conceded: int | None
    saves: int | None
    bonus: int | None
    bps: int | None
    expected_goals: float | None
    expected_assists: float | None
    expected_goals_conceded: float | None
    defensive_contribution: int | None = None
    yellow_cards: int | None = None
    red_cards: int | None = None
    own_goals: int | None = None
    penalties_missed: int | None = None
    penalties_saved: int | None = None


# --- Prior-season totals (ticket 45) ---------------------------------------------------------


@dataclass(frozen=True)
class FplPastSeason:
    """A Footballer's totals over one earlier Premier League season, a row of
    ``element-summary/{id}/`` ``history_past``. ``season`` is in the bot's form (``"2025-26"``,
    FPL writes ``"2025/26"``). Expected figures are FPL's decimal strings parsed to floats;
    fields FPL leaves out (e.g. defensive contribution before 2025/26) are ``None``, never 0.
    Costs and ICT figures are not read."""

    season: str
    code: int | None  # FPL's stable Footballer code (``element_code``)
    total_points: int | None
    minutes: int | None
    starts: int | None
    goals_scored: int | None
    assists: int | None
    clean_sheets: int | None
    goals_conceded: int | None
    saves: int | None
    bonus: int | None
    bps: int | None
    expected_goals: float | None
    expected_assists: float | None
    expected_goals_conceded: float | None
    defensive_contribution: int | None
    yellow_cards: int | None
    red_cards: int | None
    own_goals: int | None
    penalties_missed: int | None
    penalties_saved: int | None
