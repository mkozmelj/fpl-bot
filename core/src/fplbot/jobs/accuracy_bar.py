"""The "accuracy-bar" job (ticket 58): one owner DM when the Core model starts or stops beating
``ep_next`` on the season to date (both MAE and rank correlation, as ``/accuracy xp`` shows).

It runs once per newly scorable Gameweek (its deadline -90 run is stored and it is final) and
records a completion row for the latest one. What the bar said before is worked out again from
the Gameweeks up to the previous such row. Before the first, Core counts as beating ``ep_next``
exactly when advice already uses it (the owner switched over because the backtest bar was met).
A DM Telegram refuses leaves no row, so the run is tried again.
"""

import logging
from datetime import datetime

from fplbot.advice.xp_accuracy import bar
from fplbot.clock import Clock
from fplbot.delivery import texts
from fplbot.delivery.accuracy_data import AccuracyReader, result
from fplbot.delivery.owner_alerts import SendToOwner
from fplbot.jobs.runner import Job
from fplbot.jobs.scheduler import PlannedRun
from fplbot.prediction.xp_table import ModelName
from fplbot.sources.fpl import FplSource
from fplbot.store.completions import CompletionStore, gameweek_period
from fplbot.store.seasons import season_of

log = logging.getLogger(__name__)

ACCURACY_BAR_JOB = "accuracy-bar"  # the name the owner sees, and the completion rows' job


class AccuracyBar:
    def __init__(
        self,
        *,
        clock: Clock,
        reader: AccuracyReader,
        completions: CompletionStore,
        send: SendToOwner,
        model_in_use: ModelName,
    ) -> None:
        self._clock = clock
        self._reader = reader
        self._completions = completions
        self._send = send
        self._model_in_use: ModelName = model_in_use

    async def plan(self, now: datetime) -> list[PlannedRun]:
        """Planner (``Scheduler.add``): at once when the latest scorable Gameweek is new."""
        season = season_of(now)
        gameweeks = await self._reader.scored_gameweeks(season)
        if not gameweeks:
            return []
        latest = gameweeks[-1]
        if await self._completions.done(ACCURACY_BAR_JOB, season, gameweek_period(latest)):
            return []
        # Keyed by the hour: a run that failed is tried again an hour later.
        key = f"{ACCURACY_BAR_JOB}@gw{latest}@{now:%Y-%m-%dT%H}"
        return [PlannedRun(at=now, name=ACCURACY_BAR_JOB, job=self.job(), key=key)]

    def job(self) -> Job:
        async def job(fpl: FplSource) -> None:
            season = season_of(self._clock.now())
            results = [result(f) for f in await self._reader.forecasts(season)]
            if not results:
                return
            latest = results[-1].gameweek
            done = await self._completions.done_periods(
                ACCURACY_BAR_JOB, season, (gameweek_period(r.gameweek) for r in results)
            )
            if gameweek_period(latest) in done:
                return
            evaluated = [r.gameweek for r in results if gameweek_period(r.gameweek) in done]
            if evaluated:
                before = bar([r for r in results if r.gameweek <= evaluated[-1]]).met
            else:
                before = self._model_in_use == "core"
            season_to_date = bar(results)
            if season_to_date.met != before:
                core, ep_next = season_to_date.core, season_to_date.ep_next
                await self._send(
                    texts.accuracy_bar_changed(
                        season_to_date.met,
                        latest,
                        (core.mae, ep_next.mae),
                        (core.rank_correlation, ep_next.rank_correlation),
                    )
                )
                log.info("owner told: the xp bar changed at gameweek %d", latest)
            await self._completions.record(
                ACCURACY_BAR_JOB, season, gameweek_period(latest), self._clock.now()
            )

        return job
