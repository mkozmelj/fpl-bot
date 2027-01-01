"""Everything the commands advise from, read fresh from FPL: reference data, news, fixtures, the
season's stats, and the xP table worked out from them.

The same inputs as the bot's xP job (``jobs/xp_snapshot.py``, ``jobs/odds.py``), without its
database. FPL failing stops the command. The two other sources are optional: without
football-data.co.uk the team ratings use FPL's own results and xG, without last season's totals
the model uses its position priors, and ``notes`` says so.
"""

import csv
import io
import json
from collections import defaultdict
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, fields
from datetime import datetime, timedelta
from typing import Any

import httpx

from fplbot.backtest.files import VAASTAV_BASE
from fplbot.backtest.season import priors_from
from fplbot.companion.files import DataDir
from fplbot.prediction.match_evidence import match_evidence
from fplbot.prediction.models import XP_MODELS
from fplbot.prediction.scoring import scoring_rules_for
from fplbot.prediction.scout import read_news
from fplbot.prediction.snapshot import (
    FixtureIn,
    FootballerIn,
    GameweekStatsIn,
    PriorIn,
    Snapshot,
)
from fplbot.prediction.team_ratings import ScheduledFixture, team_strength
from fplbot.prediction.xp_table import ModelName, XpTable
from fplbot.sources.football_data import FootballDataError, FootballDataMatch, FootballDataSource
from fplbot.sources.fpl import (
    FplFixture,
    FplFootballer,
    FplGameweek,
    FplReference,
    FplSource,
    reference_in,
)
from fplbot.sources.fpl.parse import live_in
from fplbot.store.reference import FixtureInfo
from fplbot.store.seasons import bootstrap_season, previous_season

_FOOTBALLER = tuple(f.name for f in fields(FootballerIn))
_STATS = tuple(f.name for f in fields(GameweekStatsIn) if f.name != "gameweek")

type Fetch = Callable[[str], bytes]


class CompanionError(Exception):
    """The command can't answer; the message is for the person who ran it."""


@dataclass(frozen=True)
class ChipWindow:
    """A Chip FPL offers between two Gameweeks, both included."""

    name: str
    first: int
    last: int


@dataclass(frozen=True)
class World:
    now: datetime
    season: str
    last: FplGameweek | None  # the latest deadline passed: its picks are public
    next: FplGameweek  # the next deadline: the Gameweek advised on
    footballers: Mapping[int, FplFootballer]
    clubs: Mapping[int, str]  # short names
    fixtures: tuple[FplFixture, ...]
    chips: tuple[ChipWindow, ...]
    xp: XpTable
    stats: tuple[GameweekStatsIn, ...]  # every finished Gameweek's, per Footballer
    unread_news: frozenset[int]  # Footballers whose news the model could not read
    notes: tuple[str, ...]  # what this run had to do without

    def next_xp(self, footballer_id: int) -> float:
        """His xP in the next Gameweek (0 if he joined FPL after the data was read)."""
        if footballer_id not in self.footballers:
            return 0.0
        return self.xp.gameweek(footballer_id, self.next.id).xp

    def name(self, footballer_id: int) -> str:
        footballer = self.footballers.get(footballer_id)
        return footballer.web_name if footballer else f"#{footballer_id}"


def deadlines(
    reference: FplReference, now: datetime
) -> tuple[FplGameweek | None, FplGameweek | None]:
    """The Gameweeks of the last deadline passed and of the next one."""
    ordered = sorted(reference.gameweeks, key=lambda g: g.deadline)
    last = [g for g in ordered if g.deadline <= now]
    upcoming = [g for g in ordered if g.deadline > now]
    return (last[-1] if last else None), (upcoming[0] if upcoming else None)


async def load_world(
    fpl: FplSource,
    football_data: FootballDataSource,
    files: DataDir,
    fetch: Fetch,
    now: datetime,
    model: ModelName,
) -> World:
    """Read FPL and run ``model``. The first run of a season reads every finished Gameweek (one
    request each); later ones only what is new."""
    bootstrap = await fpl.bootstrap_static(timedelta(0))
    reference = reference_in(bootstrap)
    season = bootstrap_season(bootstrap)
    last, upcoming = deadlines(reference, now)
    if season is None or upcoming is None:
        raise CompanionError("FPL shows no deadline to come: there is nothing to advise on.")
    notes: list[str] = []
    fixtures = await fpl.fixtures()
    stats = await _stats(fpl, files, season, reference)
    priors = _priors(files, fetch, season, reference, notes)
    try:
        matches = await football_data.season_matches(season)
    except FootballDataError as error:
        matches = []
        notes.append(f"No betting odds ({error}): team ratings use FPL's results and xG only.")
    snapshot = Snapshot(
        season=season,
        next_gameweek=upcoming.id,
        scoring=scoring_rules_for(season),
        footballers=tuple(
            FootballerIn(**{k: v for k, v in asdict(f).items() if k in _FOOTBALLER})
            for f in reference.footballers
        ),
        fixtures=_rated(reference, fixtures, stats, matches, now),
        stats=stats,
        priors=priors,
        last_gameweek=max(g.id for g in reference.gameweeks),
    )
    news = read_news(snapshot)
    return World(
        now=now,
        season=season,
        last=last,
        next=upcoming,
        footballers={f.id: f for f in reference.footballers},
        clubs={c.id: c.short_name for c in reference.clubs},
        fixtures=fixtures,
        chips=_chips(bootstrap),
        xp=XP_MODELS[model](snapshot, news.overrides),
        stats=stats,
        unread_news=frozenset(leftover.footballer_id for leftover in news.leftovers),
        notes=tuple(notes),
    )


async def _stats(
    fpl: FplSource, files: DataDir, season: str, reference: FplReference
) -> tuple[GameweekStatsIn, ...]:
    """Every finished Gameweek's stats. Kept once FPL has checked them, as they are final."""
    rows: list[GameweekStatsIn] = []
    for gameweek in reference.gameweeks:
        if not gameweek.finished:
            continue
        name = f"{season}/live/gw{gameweek.id}.json"
        kept = files.read(name)
        data = json.loads(kept) if kept else await fpl.get_json(f"event/{gameweek.id}/live/")
        if data is None:
            continue
        live = live_in(data)
        if kept is None and gameweek.data_checked:
            files.write(name, json.dumps(data).encode())
        rows += [
            GameweekStatsIn(gameweek=gameweek.id, **{k: getattr(row, k) for k in _STATS})
            for row in live
        ]
    return tuple(rows)


def _priors(
    files: DataDir, fetch: Fetch, season: str, reference: FplReference, notes: list[str]
) -> dict[int, PriorIn]:
    """Last season's totals from the public vaastav archive: one file, where FPL would need a
    request per Footballer."""
    previous = previous_season(season)
    name = f"{previous}/players_raw.csv"
    body = files.read(name)
    if body is None:
        try:
            body = fetch(f"{VAASTAV_BASE}/{previous}/players_raw.csv")
        except httpx.HTTPError as error:
            notes.append(f"No {previous} totals ({type(error).__name__}): position averages used.")
            return {}
        files.write(name, body)
    players = [{"id": str(f.id), "code": str(f.code)} for f in reference.footballers if f.code]
    return priors_from(players, csv.DictReader(io.StringIO(body.decode("utf-8-sig"))))


def _rated(
    reference: FplReference,
    fixtures: tuple[FplFixture, ...],
    stats: tuple[GameweekStatsIn, ...],
    matches: list[FootballDataMatch],
    now: datetime,
) -> tuple[FixtureIn, ...]:
    """The scheduled fixtures with the goals each side is expected to score."""
    club_of = {f.id: f.club_id for f in reference.footballers}
    club_xg: defaultdict[tuple[int, int], float] = defaultdict(float)
    for row in stats:
        if row.expected_goals is not None and row.footballer_id in club_of:
            club_xg[row.gameweek, club_of[row.footballer_id]] += row.expected_goals
    known = [
        FixtureInfo(
            f.id,
            f.gameweek,
            f.kickoff,
            f.home_club_id,
            f.away_club_id,
            f.finished,
            f.home_score,
            f.away_score,
        )
        for f in fixtures
    ]
    clubs = {c.id: c.name for c in reference.clubs}
    strength = team_strength(
        clubs,
        match_evidence(matches, clubs, known, club_xg),
        [ScheduledFixture(f.id, f.home_club_id, f.away_club_id) for f in fixtures],
        now,
    )
    rated: list[FixtureIn] = []
    for f in fixtures:
        if f.gameweek is None:  # unscheduled: in no Gameweek yet
            continue
        goals = strength.fixture(f.id)
        rated.append(
            FixtureIn(
                f.id,
                f.gameweek,
                f.home_club_id,
                f.away_club_id,
                f.kickoff,
                goals.home_expected_goals,
                goals.away_expected_goals,
            )
        )
    return tuple(rated)


def _chips(bootstrap: Mapping[str, Any]) -> tuple[ChipWindow, ...]:
    chips: list[dict[str, Any]] = bootstrap.get("chips") or []
    return tuple(
        ChipWindow(str(c["name"]), int(c["start_event"]), int(c["stop_event"])) for c in chips
    )
