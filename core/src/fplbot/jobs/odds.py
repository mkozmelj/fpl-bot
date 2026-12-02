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
from datetime import datetime, time, timedelta

from fplbot.clock import UK_ZONE, Clock
from fplbot.jobs.runner import Job
from fplbot.jobs.scheduler import PlannedRun
from fplbot.prediction.match_evidence import match_evidence
from fplbot.prediction.team_ratings import ScheduledFixture, team_strength
from fplbot.sources.football_data import FootballDataSource
from fplbot.sources.fpl import FplSource
from fplbot.store.completions import CompletionStore, night_period
from fplbot.store.footballer_stats import FootballerStatsStore
from fplbot.store.reference import ReferenceStore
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
