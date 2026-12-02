"""The xP job ("xp", ticket 49): run both models and store their tables.

Each run builds a snapshot (``xp_snapshot.py``), computes the Core model and the Baseline with
the Scout overrides (``scout.py``) and stores both as the season's current run
(``store/xp.py``). It predicts from the next deadline's Gameweek, so after the last deadline of a
season nothing runs. Three triggers, each with its own ``xp`` completion row, so each runs
once:

- **final** (period ``final-gw10``): after ``gw_final`` has completed, planned as soon as that
  Gameweek's completion row is there (so also at startup, when missed).
- **morning** (period: the UK date): daily at 06:30 UK, after the 06:00 odds fetch (it waits for
  one still running). A missed one is redone at startup until the next 06:30.
- **deadline** (period ``deadline-gw11``): at deadline -90 minutes with a fresh
  ``bootstrap-static``; it first waits for the "scout" job (Claude's reading of the news the
  regex can't, ``scout.py``), whose failure doesn't stop it, and also stores FPL's ``ep_next``
  and the Scout shadow. Missed, it is redone only while the deadline hasn't passed.

A run that fails stores nothing, so advice keeps using the previous current run; the owner is
told (see ``app.py``: at the first failure) and it is not retried before the next trigger or
restart.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import asdict
from datetime import date, datetime, time, timedelta

from fplbot.clock import UK_ZONE, Clock
from fplbot.jobs.gameweek_final import GW_FINAL_COMPLETION
from fplbot.jobs.odds import OddsJob
from fplbot.jobs.runner import Job, waiting_while_updating
from fplbot.jobs.scheduler import PlannedRun, daily_occurrences
from fplbot.jobs.scout import Scout
from fplbot.jobs.xp_snapshot import SnapshotBuilder
from fplbot.prediction.baseline import baseline_xp
from fplbot.prediction.settings import MODEL_IN_USE
from fplbot.prediction.snapshot import Snapshot
from fplbot.prediction.xp_model import core_xp
from fplbot.prediction.xp_table import ModelName, XpTable
from fplbot.sources.fpl import BOOTSTRAP_MAX_AGE, FplSource
from fplbot.store.completions import CompletionStore, gameweek_period, night_period
from fplbot.store.reference import GameweekInfo, ReferenceStore
from fplbot.store.seasons import season_of
from fplbot.store.xp import XpFixtureRow, XpFootballerRow, XpStore, XpTrigger

log = logging.getLogger(__name__)

XP_JOB = "xp"  # the name the owner sees, and the completion rows' job
XP_AT = time(6, 30)  # UK
BEFORE_DEADLINE = timedelta(minutes=90)
# The deadline run wants the latest news: it reuses only a bootstrap-static this fresh (e.g. the
# reference refresh that runs at the same moment).
JUST_FETCHED = timedelta(minutes=5)

# Runs a Gameweek's "scout" job to the end, whether or not it succeeds.
type RunScout = Callable[[int], Awaitable[object]]


def final_period(gameweek: int) -> str:
    return f"final-{gameweek_period(gameweek)}"


def deadline_period(gameweek: int) -> str:
    return f"deadline-{gameweek_period(gameweek)}"


class XpJob:
    def __init__(
        self,
        *,
        clock: Clock,
        snapshots: SnapshotBuilder,
        store: XpStore,
        reference: ReferenceStore,
        completions: CompletionStore,
        odds: OddsJob,
        scout: Scout,
        run_scout: RunScout,
        model_in_use: ModelName = MODEL_IN_USE,
    ) -> None:
        self._clock = clock
        self._snapshots = snapshots
        self._store = store
        self._reference = reference
        self._completions = completions
        self._odds = odds
        self._scout = scout
        self._run_scout = run_scout
        self._model_in_use: ModelName = model_in_use
        # Catch-up may start several triggers at once: one run at a time, in turn.
        self._lock = asyncio.Lock()

    async def plan(self, now: datetime) -> list[PlannedRun]:
        """Planner (``Scheduler.add``): whatever has no completion row yet."""
        deadlines = await self._reference.deadlines(now)
        if deadlines.next is None:  # no reference data yet, or no Gameweek left to predict
            return []
        season = season_of(now)
        previous, upcoming = daily_occurrences(now, XP_AT, UK_ZONE)
        # Each planned run by its completion period.
        wanted: dict[str, PlannedRun] = {}
        # The latest morning run stays due until the next one; the next is planned ahead.
        for moment, grace in ((previous, upcoming - previous), (upcoming, timedelta(days=1))):
            day = moment.astimezone(UK_ZONE).date()
            wanted[night_period(day)] = self._planned(
                moment, self.morning(day), night_period(day), grace
            )
        final = await self._latest_final(season, deadlines.last)
        if final is not None:
            period = final_period(final)
            wanted[period] = self._planned(now, self.after_final(final), period)
        period = deadline_period(deadlines.next.id)
        wanted[period] = self._planned(
            deadlines.next.deadline - BEFORE_DEADLINE,
            self.before_deadline(deadlines.next.id),
            period,
            BEFORE_DEADLINE,  # missed: redone only while the deadline hasn't passed
        )
        done = await self._completions.done_periods(XP_JOB, season, wanted)
        return [run for period, run in wanted.items() if period not in done]

    async def _latest_final(self, season: str, last: GameweekInfo | None) -> int | None:
        """The latest of the last deadline's Gameweek and the one before with a ``gw_final``
        completion row."""
        if last is None:
            return None
        candidates = [gw for gw in (last.id - 1, last.id) if gw >= 1]
        done = await self._completions.done_periods(
            GW_FINAL_COMPLETION, season, (gameweek_period(gw) for gw in candidates)
        )
        return max((gw for gw in candidates if gameweek_period(gw) in done), default=None)

    async def next_runs(self, now: datetime) -> list[tuple[XpTrigger, datetime, int | None]]:
        """The next scheduled morning and deadline -90 runs after ``now``, for ``/status``:
        ``(trigger, when, Gameweek of a deadline run)``, soonest first."""
        deadlines = await self._reference.deadlines(now)
        if deadlines.next is None:
            return []
        runs: list[tuple[XpTrigger, datetime, int | None]] = [
            ("morning", daily_occurrences(now, XP_AT, UK_ZONE)[1], None)
        ]
        gameweeks = await self._reference.gameweeks(season_of(now))
        for gameweek in gameweeks:
            at = gameweek.deadline - BEFORE_DEADLINE
            if at > now:
                runs.append(("deadline", at, gameweek.id))
                break
        return sorted(runs, key=lambda run: run[1])

    def morning(self, day: date) -> Job:
        """The 06:30 UK run of ``day``."""
        return self._job("morning", night_period(day))

    def after_final(self, gameweek: int) -> Job:
        """The run after ``gameweek`` became final."""
        return self._job("final", final_period(gameweek))

    def before_deadline(self, gameweek: int) -> Job:
        """``gameweek``'s deadline -90 run; does nothing once its deadline has passed."""
        return self._job("deadline", deadline_period(gameweek), gameweek)

    def _planned(
        self, at: datetime, job: Job, period: str, grace: timedelta | None = None
    ) -> PlannedRun:
        key = f"{XP_JOB}@{period}"
        if grace is None:
            return PlannedRun(at=at, name=XP_JOB, job=job, key=key)
        return PlannedRun(at=at, name=XP_JOB, job=job, key=key, grace=grace)

    def _job(self, trigger: XpTrigger, period: str, deadline_gameweek: int | None = None) -> Job:
        async def job(fpl: FplSource) -> None:
            if trigger == "morning":
                await self._odds.idle()  # a catch-up may start both: rate the teams first
            async with self._lock:
                now = self._clock.now()
                season = season_of(now)
                if await self._completions.done(XP_JOB, season, period):
                    return
                upcoming = (await self._reference.deadlines(now)).next
                if upcoming is None:
                    return
                if deadline_gameweek is not None and upcoming.id != deadline_gameweek:
                    log.info("xp: gameweek %d deadline has passed: run skipped", deadline_gameweek)
                    return
                if trigger == "deadline":
                    await self._run_scout(upcoming.id)  # this run reads what it stores
                snapshot = await self._snapshots.build(
                    fpl,
                    season,
                    upcoming.id,
                    max_age=JUST_FETCHED if trigger == "deadline" else BOOTSTRAP_MAX_AGE,
                )
                await self._run(snapshot, trigger)
                await self._completions.record(XP_JOB, season, period, self._clock.now())

        return waiting_while_updating(job, self._clock)

    async def _run(self, snapshot: Snapshot, trigger: XpTrigger) -> None:
        scout = await self._scout.overrides(snapshot)
        core = core_xp(snapshot, scout.applied)
        baseline = baseline_xp(snapshot, scout.applied)
        ep_next = {f.id: f.ep_next for f in snapshot.footballers} if trigger == "deadline" else {}
        footballers = [
            XpFootballerRow(f, core.decayed[f], baseline.decayed[f], ep_next.get(f))
            for f in sorted(core.decayed)
        ]
        await self._store.save(
            snapshot.season,
            gameweek=core.gameweeks[0],
            last_gameweek=core.gameweeks[-1],
            trigger=trigger,
            computed_at=self._clock.now(),
            model_in_use=self._model_in_use,
            footballers=footballers,
            fixtures=_fixture_rows(core, baseline),
        )
        await self._scout.save_regex(snapshot, scout)
        if trigger == "deadline":
            await self._scout.save_shadow(snapshot, scout, self._model_in_use)
        log.info(
            "xp run (%s) stored for gameweeks %d-%d", trigger, core.gameweeks[0], core.gameweeks[-1]
        )


def _fixture_rows(core: XpTable, baseline: XpTable) -> list[XpFixtureRow]:
    """Both tables as one row per Footballer and fixture: they share the minutes model, so start
    probability and xMins are the same."""
    baseline_xp_of = {(r.footballer_id, r.fixture_id): r.xp for r in baseline.fixtures}
    rows: list[XpFixtureRow] = []
    for row in core.fixtures:
        if row.components is None:
            raise ValueError("the Core model gives components")
        rows.append(
            XpFixtureRow(
                footballer_id=row.footballer_id,
                fixture_id=row.fixture_id,
                gameweek=row.gameweek,
                start_probability=row.start_probability,
                xmins=row.xmins,
                core_xp=row.xp,
                baseline_xp=baseline_xp_of[row.footballer_id, row.fixture_id],
                **asdict(row.components),
            )
        )
    return rows
