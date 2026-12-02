"""Scout overrides around the xP job (ticket 54): which overrides advice gets, and the shadow
comparison that decides whether Claude-derived ones may ever count.

Every xP run reads FPL's news with the regex (``prediction/scout.py``), applies it and stores it
(source ``regex``). Claude-derived overrides (source ``claude``, stored by ticket 56) are applied
only while ``claude_live`` (``settings.CLAUDE_OVERRIDES_LIVE``) is on.

The deadline -90 run also stores the **shadow** of its Gameweek: xMins and xP with no overrides,
with the regex, and with the regex and Claude, whatever the setting, for each Footballer where
the three differ. The "scout-shadow" job (``ShadowScoring``) adds the actual minutes and points
once the Gameweek has its ``gw_final`` completion row.
"""

import logging
import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime

from fplbot.clock import Clock
from fplbot.jobs.gameweek_final import GW_FINAL_COMPLETION
from fplbot.jobs.runner import Job
from fplbot.jobs.scheduler import PlannedRun
from fplbot.prediction.baseline import baseline_xp
from fplbot.prediction.scout import ScoutReading, read_news
from fplbot.prediction.settings import DEFAULT_SETTINGS
from fplbot.prediction.snapshot import Override, Snapshot
from fplbot.prediction.xp_model import core_xp, horizon
from fplbot.prediction.xp_table import ModelName
from fplbot.sources.fpl import FplSource
from fplbot.store.completions import CompletionStore, gameweek_period
from fplbot.store.scout import ScoutOverrideRow, ScoutShadowRow, ScoutStore
from fplbot.store.seasons import season_of

log = logging.getLogger(__name__)

SHADOW_JOB = "scout-shadow"  # the name the owner sees


@dataclass(frozen=True)
class ScoutOverrides:
    """The shared overrides for one snapshot."""

    reading: ScoutReading  # the regex's overrides and the leftovers it could not read
    claude: tuple[Override, ...]  # stored Claude-derived overrides for the snapshot's horizon
    claude_live: bool

    @property
    def applied(self) -> tuple[Override, ...]:
        """What advice gets, in order. A Member's own overrides go after these."""
        return (*self.reading.overrides, *(self.claude if self.claude_live else ()))


class Scout:
    def __init__(self, store: ScoutStore, *, claude_live: bool) -> None:
        self._store = store
        self.claude_live = claude_live

    async def overrides(self, snapshot: Snapshot) -> ScoutOverrides:
        """Read ``snapshot``'s news and the stored Claude overrides. Writes nothing."""
        rows = await self._store.overrides(
            snapshot.season, "claude", horizon(snapshot, DEFAULT_SETTINGS)
        )
        return ScoutOverrides(read_news(snapshot), tuple(map(_override, rows)), self.claude_live)

    async def save_regex(self, snapshot: Snapshot, scout: ScoutOverrides) -> None:
        """Store the regex overrides as those of the Gameweeks ``snapshot`` predicts."""
        gameweeks = horizon(snapshot, DEFAULT_SETTINGS)
        if not gameweeks:
            return
        await self._store.replace_overrides(
            snapshot.season,
            "regex",
            [_row(o, o.gameweek) for o in scout.reading.overrides if o.gameweek is not None],
            first_gameweek=gameweeks[0],
            last_gameweek=gameweeks[-1],
        )

    async def save_claude(
        self, season: str, gameweek: int, overrides: Sequence[tuple[Override, str]]
    ) -> None:
        """Make ``overrides`` (each with Claude's confidence) the Claude-derived ones of
        ``gameweek``. At most one per Footballer; ``Override.gameweek`` is ignored."""
        await self._store.replace_overrides(
            season,
            "claude",
            [_row(override, gameweek, confidence) for override, confidence in overrides],
            first_gameweek=gameweek,
            last_gameweek=gameweek,
        )

    async def save_shadow(
        self, snapshot: Snapshot, scout: ScoutOverrides, model: ModelName
    ) -> None:
        """Store the shadow of the snapshot's next Gameweek with ``model``'s xP."""
        rows = shadow_rows(snapshot, scout, model)
        await self._store.replace_shadow(snapshot.season, snapshot.next_gameweek, rows)
        log.info("scout shadow stored for gameweek %d: %d rows", snapshot.next_gameweek, len(rows))


def shadow_rows(
    snapshot: Snapshot, scout: ScoutOverrides, model: ModelName
) -> list[ScoutShadowRow]:
    """The next Gameweek three ways, for each Footballer where they differ."""
    run = core_xp if model == "core" else baseline_xp
    gameweek = snapshot.next_gameweek
    regex = scout.reading.overrides
    ways: list[dict[int, tuple[float, float]]] = []
    for overrides in ((), regex, (*regex, *scout.claude)):
        table = run(snapshot, overrides)
        xmins = dict.fromkeys((f.id for f in snapshot.footballers), 0.0)
        for row in table.fixtures:
            if row.gameweek == gameweek:
                xmins[row.footballer_id] += row.xmins
        xp = {r.footballer_id: r.xp for r in table.by_gameweek if r.gameweek == gameweek}
        ways.append({f: (minutes, xp.get(f, 0.0)) for f, minutes in xmins.items()})
    none, with_regex, with_claude = ways
    return [
        ScoutShadowRow(
            gameweek,
            footballer,
            model,
            xmins_none=none[footballer][0],
            xmins_regex=with_regex[footballer][0],
            xmins_claude=with_claude[footballer][0],
            xp_none=none[footballer][1],
            xp_regex=with_regex[footballer][1],
            xp_claude=with_claude[footballer][1],
        )
        for footballer in sorted(none)
        if not (
            _same(none[footballer], with_regex[footballer])
            and _same(none[footballer], with_claude[footballer])
        )
    ]


class ShadowScoring:
    """The "scout-shadow" job: score shadow rows once their Gameweek is final."""

    def __init__(self, *, clock: Clock, store: ScoutStore, completions: CompletionStore) -> None:
        self._clock = clock
        self._store = store
        self._completions = completions

    async def plan(self, now: datetime) -> list[PlannedRun]:
        """Planner (``Scheduler.add``): at once when a final Gameweek has unscored rows."""
        due = await self._due(season_of(now))
        if not due:
            return []
        # Keyed by the hour: a run that failed is tried again an hour later.
        key = f"{SHADOW_JOB}@gw{due[-1]}@{now:%Y-%m-%dT%H}"
        return [PlannedRun(at=now, name=SHADOW_JOB, job=self.job(), key=key)]

    def job(self) -> Job:
        async def job(fpl: FplSource) -> None:
            now = self._clock.now()
            season = season_of(now)
            for gameweek in await self._due(season):
                scored = await self._store.score_shadow(season, gameweek, now)
                log.info("scout shadow scored for gameweek %d: %d rows", gameweek, scored)

        return job

    async def _due(self, season: str) -> list[int]:
        gameweeks = await self._store.scorable_gameweeks(season)
        if not gameweeks:
            return []
        done = await self._completions.done_periods(
            GW_FINAL_COMPLETION, season, (gameweek_period(gw) for gw in gameweeks)
        )
        return [gw for gw in gameweeks if gameweek_period(gw) in done]


def _same(a: tuple[float, float], b: tuple[float, float]) -> bool:
    return all(math.isclose(x, y, abs_tol=1e-9) for x, y in zip(a, b, strict=True))


def _row(override: Override, gameweek: int, confidence: str | None = None) -> ScoutOverrideRow:
    values = asdict(override) | {"gameweek": gameweek}
    return ScoutOverrideRow(**values, confidence=confidence)


def _override(row: ScoutOverrideRow) -> Override:
    values = asdict(row)
    del values["confidence"]
    return Override(**values)
