"""The odds job (ticket 46): football-data.co.uk at 06:00 UK, then team strength.

Daily at 06:00 UK (job "odds"), and caught up later the same day when missed (a restart, a late
start): read the current season's CSV (``sources/football_data.py``), join it to FPL's clubs,
fixtures and stored per-Gameweek xG, fit team strength (``prediction/team_ratings.py``) and
store only the derived run: club ratings and every fixture's expected goals. Then the day's
``odds`` completion row, so a re-run the same day makes no request. The xP job (06:30) reads
the latest run.

Fail-soft: if the source is down the job fails and stores nothing, so the last ratings stay in
use. It is not retried the same day; failures go through the usual incident path, which tells
the owner on the second failure in a row, i.e. after 2 days, and once when it recovers.

The job needs FPL's clubs to name the CSV's clubs, so it is planned only once reference data
for the season is stored (the startup refresh stores it, then the scheduler re-plans).
"""

import asyncio
import logging
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime, time, timedelta

from fplbot.clock import UK_ZONE, Clock
from fplbot.jobs.runner import Job
from fplbot.jobs.scheduler import PlannedRun
from fplbot.prediction.team_ratings import MatchEvidence, ScheduledFixture, team_strength
from fplbot.sources.football_data import FootballDataMatch, FootballDataSource, club_id_of
from fplbot.sources.fpl import FplSource
from fplbot.store.completions import CompletionStore, night_period
from fplbot.store.footballer_stats import FootballerStatsStore
from fplbot.store.reference import FixtureInfo, ReferenceStore
from fplbot.store.seasons import season_of
from fplbot.store.team_strength import TeamStrengthStore

log = logging.getLogger(__name__)

ODDS_JOB = "odds"  # the job name the owner sees, and its completion row
ODDS_AT = time(6, 0)
# A missed 06:00 run is caught up until the end of the UK day.
CATCH_UP_GRACE = timedelta(hours=18)


class OddsJob:
    def __init__(
        self,
        *,
        clock: Clock,
        football_data: FootballDataSource,
        reference: ReferenceStore,
        stats: FootballerStatsStore,
        team_strength: TeamStrengthStore,
        completions: CompletionStore,
    ) -> None:
        self._clock = clock
        self._football_data = football_data
        self._reference = reference
        self._stats = stats
        self._team_strength = team_strength
        self._completions = completions
        self._lock = asyncio.Lock()  # held while a run is rating

    async def idle(self) -> None:
        """Wait for a run in progress, if any (the xP job reads its ratings)."""
        async with self._lock:
            pass

    async def plan(self, now: datetime) -> list[PlannedRun]:
        """Planner (``Scheduler.add``): today's 06:00 UK run unless done, and tomorrow's."""
        season = season_of(now)
        if not await self._reference.club_names(season):
            return []
        today = now.astimezone(UK_ZONE).date()
        done_today = await self._completions.done(ODDS_JOB, season, night_period(today))
        runs = [
            PlannedRun(
                datetime.combine(day, ODDS_AT, UK_ZONE),
                ODDS_JOB,
                self.job(),
                grace=CATCH_UP_GRACE,
            )
            for day in (today, today + timedelta(days=1))
            if day != today or not done_today
        ]
        return [run for run in runs if run.at + run.grace >= now]

    def job(self) -> Job:
        async def job(fpl: FplSource) -> None:
            async with self._lock:
                await self._rate()

        return job

    async def _rate(self) -> None:
        now = self._clock.now()
        season = season_of(now)
        period = night_period(now.astimezone(UK_ZONE).date())
        if await self._completions.done(ODDS_JOB, season, period):
            log.info("team strength for %s already rated", period)
            return
        matches = await self._football_data.season_matches(season)
        clubs = await self._reference.club_names(season)
        fixtures = await self._reference.fixtures(season)
        evidence = match_evidence(
            matches, clubs, fixtures, await self._stats.club_expected_goals(season)
        )
        scheduled = [ScheduledFixture(f.id, f.home_club_id, f.away_club_id) for f in fixtures]
        strength = team_strength(clubs, evidence, scheduled, now)
        await self._team_strength.save(
            season,
            now,
            base=strength.base,
            home_advantage=strength.home_advantage,
            matches=strength.matches,
            ratings={
                club: (strength.attack[club], strength.defence[club]) for club in strength.attack
            },
            expected_goals={
                f.fixture_id: (f.home_expected_goals, f.away_expected_goals)
                for f in strength.fixtures
            },
        )
        await self._completions.record(ODDS_JOB, season, period, now)
        log.info(
            "team strength rated from %d matches for %d fixtures",
            strength.matches,
            len(strength.fixtures),
        )


def match_evidence(
    matches: Iterable[FootballDataMatch],
    clubs: Mapping[int, str],
    fixtures: Sequence[FixtureInfo],
    club_xg: Mapping[tuple[int, int], float],
) -> list[MatchEvidence]:
    """The played matches as evidence: each CSV match with its FPL xG (from the FPL fixture of
    the same home and away club, which meet once a season), plus FPL's finished fixtures the
    CSV doesn't have yet (FPL's score and xG only). Matches of clubs FPL doesn't know are
    skipped."""
    ids_by_name = {name: club for club, name in clubs.items()}
    fpl_xg = _fixture_xg(fixtures, club_xg)
    finished = {(f.home_club_id, f.away_club_id): f for f in fixtures if f.finished}
    evidence: list[MatchEvidence] = []
    seen: set[tuple[int, int]] = set()
    unknown = 0
    for match in matches:
        home, away = club_id_of(match.home, ids_by_name), club_id_of(match.away, ids_by_name)
        if home is None or away is None:
            unknown += 1
            continue
        fixture = finished.get((home, away))
        seen.add((home, away))
        evidence.append(
            MatchEvidence(
                home_club_id=home,
                away_club_id=away,
                played_at=match.kickoff,
                goals=match.goals,
                closing_odds=match.closing_odds,
                closing_over_under=match.closing_over_under,
                match_xg=match.match_xg,
                fpl_xg=fpl_xg.get(fixture.id) if fixture else None,
            )
        )
    if unknown:
        log.info("football-data: %d matches of clubs FPL doesn't know skipped", unknown)
    for pair, fixture in sorted(finished.items()):
        if pair in seen or fixture.kickoff is None:
            continue
        home_score, away_score = fixture.home_score, fixture.away_score
        score = None if home_score is None or away_score is None else (home_score, away_score)
        evidence.append(
            MatchEvidence(
                home_club_id=fixture.home_club_id,
                away_club_id=fixture.away_club_id,
                played_at=fixture.kickoff,
                goals=score,
                fpl_xg=fpl_xg.get(fixture.id),
            )
        )
    return evidence


def _fixture_xg(
    fixtures: Sequence[FixtureInfo], club_xg: Mapping[tuple[int, int], float]
) -> dict[int, tuple[float, float]]:
    """FPL xG per finished fixture, from per-Gameweek club sums. A club with two fixtures in a
    Gameweek (a double) can't be split between them, so those fixtures get none."""
    played = Counter(
        (f.gameweek, club)
        for f in fixtures
        if f.gameweek is not None
        for club in (f.home_club_id, f.away_club_id)
    )
    xg: dict[int, tuple[float, float]] = {}
    for f in fixtures:
        if not f.finished or f.gameweek is None:
            continue
        home, away = (f.gameweek, f.home_club_id), (f.gameweek, f.away_club_id)
        if played[home] == 1 and played[away] == 1 and home in club_xg and away in club_xg:
            xg[f.id] = (club_xg[home], club_xg[away])
    return xg
