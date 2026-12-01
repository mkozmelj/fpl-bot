"""Prior-season totals (ticket 45, job "priors"): the xP model's early-season priors.

Once a season (and so once at first run), the job asks ``element-summary/{id}/`` about every
stored Footballer of the season (about 700 requests) and keeps only the previous season's
``history_past`` row, keyed by FPL's stable ``code`` (``store/priors.py``). It runs at the
limiter's lowest priority (the Elite sampler's), so it never holds up a Member's command, the
Price alert or the routine jobs.

Each Footballer's row is written as soon as he is read, so a run stopped by a failure or a
restart resumes with the Footballers not yet asked. When none is left the job writes the
``priors`` completion row (period: the previous season, e.g. ``"2025-26"``); with it the
planner plans nothing and no request is made until the next season. Planning waits until the
season's reference data is stored (the list of Footballers); a run that fails is tried again
an hour later. Footballers who join after the read have no prior (the model falls back to its
position prior).
"""

import asyncio
import logging
from datetime import datetime

from fplbot.clock import Clock
from fplbot.jobs.runner import Job, waiting_while_updating
from fplbot.jobs.scheduler import PlannedRun
from fplbot.sources.fpl import FplSource, Priority
from fplbot.store.completions import CompletionStore
from fplbot.store.priors import PriorStore, previous_season
from fplbot.store.seasons import season_of

log = logging.getLogger(__name__)

PRIORS_JOB = "priors"  # the name the owner sees, and the completion row's job
PRIORS_PRIORITY = Priority.ELITE  # the lowest


class Priors:
    def __init__(self, *, clock: Clock, store: PriorStore, completions: CompletionStore) -> None:
        self._clock = clock
        self._store = store
        self._completions = completions
        # A run still going when the next hour's is planned: the later one waits, then finds
        # nothing left to ask.
        self._lock = asyncio.Lock()

    async def plan(self, now: datetime) -> list[PlannedRun]:
        """Planner (``Scheduler.add``): a run now, unless this season's read is complete or
        its Footballers are not stored yet."""
        season = season_of(now)
        if await self._done(season) or not await self._store.has_footballers(season):
            return []
        # Keyed by the hour: a run that failed (e.g. a 403) is tried again an hour later.
        key = f"{PRIORS_JOB}@{now:%Y-%m-%dT%H}"
        return [
            PlannedRun(at=now, name=PRIORS_JOB, job=self.job(), priority=PRIORS_PRIORITY, key=key)
        ]

    def job(self) -> Job:
        async def job(fpl: FplSource) -> None:
            async with self._lock:
                season = season_of(self._clock.now())
                if await self._done(season):
                    return
                wanted = previous_season(season)
                missing = await self._store.missing(season)
                for footballer, code in missing:
                    seasons = await fpl.past_seasons(footballer)
                    past = next((s for s in seasons or () if s.season == wanted), None)
                    await self._store.save(season, code, past, self._clock.now())
                await self._completions.record(PRIORS_JOB, season, wanted, self._clock.now())
                log.info("priors from %s stored: %d footballers read", wanted, len(missing))

        return waiting_while_updating(job, self._clock)

    async def _done(self, season: str) -> bool:
        return await self._completions.done(PRIORS_JOB, season, previous_season(season))
