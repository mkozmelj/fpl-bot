"""The owner's ``/status`` (ticket 23): read-only, owner-only.

Uptime and deploy version, the last completion of each ingestion job, whether Neon answers,
the database size, the last xP run with the model in use and the next scheduled ones
(ticket 49), and whether Claude is configured, with today's ``/why`` calls and the month's
tokens (ticket 55), and the latest Scout leftover count (ticket 56). Compute hours need a Neon
API key, so they are not read (see store/usage.py).
"""

import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta

from fplbot.clock import UK_ZONE, Clock
from fplbot.delivery import texts
from fplbot.delivery.xp import XpReader
from fplbot.explain.claude import Claude
from fplbot.store.completions import CompletionStore
from fplbot.store.scout import ScoutRunInfo
from fplbot.store.seasons import season_of
from fplbot.store.usage import ClaudeUsageStore, DatabaseUsage
from fplbot.store.xp import XpStore, XpTrigger

log = logging.getLogger(__name__)

STATUS_JOBS = ("price_archive", "picks", "elite", "gw_final", "odds")
MB = 1024 * 1024

# The xP job's next scheduled runs after a moment: (trigger, when, Gameweek of a deadline run).
type NextXpRuns = Callable[[datetime], Awaitable[list[tuple[XpTrigger, datetime, int | None]]]]

# The "scout" job's counts for the latest Gameweek of a season it ran for.
type LatestScoutRun = Callable[[str], Awaitable[ScoutRunInfo | None]]


class OwnerStatus:
    def __init__(
        self,
        *,
        clock: Clock,
        started_at: datetime,
        version: str,
        completions: CompletionStore,
        usage: DatabaseUsage,
        xp: XpReader,
        xp_store: XpStore,
        next_xp_runs: NextXpRuns,
        claude: Claude,
        claude_usage: ClaudeUsageStore,
        scout_runs: LatestScoutRun,
    ) -> None:
        self._clock = clock
        self._started_at = started_at
        self._version = version
        self._completions = completions
        self._usage = usage
        self._xp = xp
        self._xp_store = xp_store
        self._next_xp_runs = next_xp_runs
        self._claude = claude
        self._claude_usage = claude_usage
        self._scout_runs = scout_runs

    async def report(self) -> str:
        uptime = _duration(self._clock.now() - self._started_at)
        lines = [
            texts.STATUS_TITLE,
            texts.status_uptime(uptime, self._version),
            texts.STATUS_COMPLETIONS,
        ]
        try:
            latest = await self._completions.latest(STATUS_JOBS)
            size = await self._usage.size_bytes()
            xp_lines = await self._xp_lines()
            claude_line = await self._claude_line()
            scout_line = await self._scout_line()
        except Exception as error:  # the database is down: say so instead of failing
            log.warning("status: database unreachable: %s", type(error).__name__)
            lines.extend(texts.status_completion_unknown(job) for job in STATUS_JOBS)
            lines.append(texts.NEON_UNREACHABLE)
            xp_lines = [texts.status_xp_unknown(self._xp.model_in_use)]
            claude_line = texts.status_claude_unknown(self._claude.configured)
            scout_line = texts.STATUS_SCOUT_UNKNOWN
        else:
            for job in STATUS_JOBS:
                done = latest.get(job)
                period, at = (done.period, done.completed_at) if done else (None, None)
                lines.append(texts.status_completion(job, period, at))
            lines.append(texts.NEON_REACHABLE)
            lines.append(texts.database_size(*storage_share(size, self._usage.storage_limit_bytes)))
        lines.append(texts.COMPUTE_HOURS_UNREADABLE)
        lines.append(scout_line)
        lines.extend(xp_lines)
        lines.append(claude_line)
        return "\n".join(lines)

    async def _xp_lines(self) -> list[str]:
        now = self._clock.now()
        run = await self._xp_store.current_run(season_of(now))
        last = None if run is None else (run.computed_at, run.trigger, run.gameweek)
        return [
            texts.status_xp(last, self._xp.model_in_use),
            texts.status_next_xp(await self._next_xp_runs(now)),
        ]

    async def _claude_line(self) -> str:
        today = self._clock.now().astimezone(UK_ZONE).date()
        month = await self._claude.month_usage()
        return texts.status_claude(
            self._claude.configured,
            await self._claude_usage.why_calls(today),
            month.tokens,
            month.ceiling,
        )

    async def _scout_line(self) -> str:
        run = await self._scout_runs(season_of(self._clock.now()))
        if run is None:
            return texts.STATUS_SCOUT_NEVER
        return texts.status_scout(run.gameweek, run.leftovers, run.overrides)


def storage_share(size: int, limit: int) -> tuple[float, int, int]:
    """(size in MB, limit in MB, whole percent used)."""
    return size / MB, limit // MB, size * 100 // limit


def _duration(elapsed: timedelta) -> str:
    minutes = int(elapsed.total_seconds() // 60)
    days, minutes = divmod(minutes, 24 * 60)
    hours, minutes = divmod(minutes, 60)
    return texts.duration(days, hours, minutes)
