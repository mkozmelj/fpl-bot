"""Scout overrides around the xP job (tickets 54 and 56): which overrides advice gets, the
Claude reading of what the regex could not, and the shadow comparison that decides whether
Claude-derived overrides may ever count.

Every xP run reads FPL's news with the regex (``prediction/scout.py``), applies it and stores it
(source ``regex``). Claude-derived overrides (source ``claude``) are applied only while
``claude_live`` (``settings.CLAUDE_OVERRIDES_LIVE``) is on.

The deadline -90 xP run first runs the "scout" job (``LeftoverScout``), once per Gameweek: the
news lines the regex could not read whose text changed since the previous deadline go to Claude
in one call (``explain/scout.py``), and its answer becomes that Gameweek's Claude overrides.
With no such lines Claude is not called; with no answer (no key included) there are none.

The deadline -90 run also stores the **shadow** of its Gameweek: xMins and xP with no overrides,
with the regex, and with the regex and Claude, whatever the setting, for each Footballer where
the three differ. The "scout-shadow" job (``ShadowScoring``) adds the actual minutes and points
once the Gameweek has its ``gw_final`` completion row.
"""

import logging
import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

from fplbot.clock import UK_ZONE, Clock
from fplbot.explain import scout as claude_scout
from fplbot.explain.claude import Claude
from fplbot.jobs.gameweek_final import GW_FINAL_COMPLETION
from fplbot.jobs.runner import Job, waiting_while_updating
from fplbot.jobs.scheduler import PlannedRun
from fplbot.jobs.xp_snapshot import SnapshotBuilder
from fplbot.prediction.models import XP_MODELS
from fplbot.prediction.scout import Leftover, ScoutReading, read_news
from fplbot.prediction.settings import DEFAULT_SETTINGS
from fplbot.prediction.snapshot import Override, Snapshot
from fplbot.prediction.xp_model import horizon
from fplbot.prediction.xp_table import ModelName
from fplbot.sources.fpl import BOOTSTRAP_MAX_AGE, FplSource
from fplbot.store.completions import CompletionStore, gameweek_period
from fplbot.store.price_history import PriceHistoryStore
from fplbot.store.reference import ReferenceStore
from fplbot.store.scout import ScoutOverrideRow, ScoutShadowRow, ScoutStore
from fplbot.store.seasons import season_of

log = logging.getLogger(__name__)

SCOUT_JOB = "scout"  # the name the owner sees, and the completion rows' job
SHADOW_JOB = "scout-shadow"

TASK = (
    "Task: each entry of the data is FPL's own news line about one Footballer. Say how each "
    "line changes the Footballer's chances for his club's next match."
)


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
    run = XP_MODELS[model]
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


class LeftoverScout:
    """The "scout" job: Claude's reading of one Gameweek's changed leftovers, once."""

    def __init__(
        self,
        *,
        clock: Clock,
        claude: Claude,
        scout: Scout,
        store: ScoutStore,
        snapshots: SnapshotBuilder,
        reference: ReferenceStore,
        news: PriceHistoryStore,
        completions: CompletionStore,
    ) -> None:
        self._clock = clock
        self._claude = claude
        self._scout = scout
        self._store = store
        self._snapshots = snapshots
        self._reference = reference
        self._news = news
        self._completions = completions

    def job(self, gameweek: int, *, max_age: timedelta = BOOTSTRAP_MAX_AGE) -> Job:
        """Read ``gameweek``'s leftovers from a ``bootstrap-static`` no older than ``max_age``;
        does nothing once its deadline has passed or the job has completed for it."""

        async def job(fpl: FplSource) -> None:
            now = self._clock.now()
            season = season_of(now)
            period = gameweek_period(gameweek)
            if await self._completions.done(SCOUT_JOB, season, period):
                return
            upcoming = (await self._reference.deadlines(now)).next
            if upcoming is None or upcoming.id != gameweek:
                return
            snapshot = await self._snapshots.build(fpl, season, gameweek, max_age=max_age)
            leftovers = await self._changed(season, gameweek, read_news(snapshot).leftovers)
            calling = bool(leftovers) and await self._claude.available()
            called_on = self._clock.now().astimezone(UK_ZONE).date() if calling else None
            suggestions = await self._ask(fpl, leftovers) if calling else []
            await self._scout.save_claude(
                season, gameweek, [(_suggested(s), s.confidence) for s in suggestions]
            )
            await self._store.save_run(
                season, gameweek, len(leftovers), len(suggestions), called_on=called_on
            )
            await self._completions.record(SCOUT_JOB, season, period, self._clock.now())
            log.info(
                "scout for gameweek %d: %d leftovers, %d claude overrides",
                gameweek,
                len(leftovers),
                len(suggestions),
            )

        return waiting_while_updating(job, self._clock)

    async def _changed(
        self, season: str, gameweek: int, leftovers: Sequence[Leftover]
    ) -> list[Leftover]:
        """The ``leftovers`` whose news text differs from what the news log showed at the
        deadline before ``gameweek``'s (all of them if there is none, or no row that old)."""
        before = [g.deadline for g in await self._reference.gameweeks(season) if g.id < gameweek]
        if not before:
            return list(leftovers)
        then = await self._news.news_at(season, max(before))
        return [x for x in leftovers if then.get(x.footballer_id, "").strip() != x.news]

    async def _ask(
        self, fpl: FplSource, leftovers: Sequence[Leftover]
    ) -> list[claude_scout.Suggestion]:
        """Claude's overrides for ``leftovers``; none when there is nothing usable."""
        reference = await fpl.reference()  # the copy the snapshot was just built from
        footballers = {f.id: f for f in reference.footballers}
        clubs = {c.id: c.name for c in reference.clubs}
        lines = [
            {
                "footballer_id": x.footballer_id,
                "name": footballers[x.footballer_id].web_name,
                "club": clubs.get(footballers[x.footballer_id].club_id, "?"),
                "news": x.news,
            }
            for x in leftovers
        ]
        suggestions = await claude_scout.ask(
            self._claude, TASK, {"news": lines}, footballers={x.footballer_id for x in leftovers}
        )
        return suggestions or []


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


def _suggested(suggestion: claude_scout.Suggestion) -> Override:
    return Override(
        suggestion.footballer_id,
        start_probability_change=suggestion.start_probability_change,
        minutes_change=suggestion.minutes_change,
    )


def _same(a: tuple[float, float], b: tuple[float, float]) -> bool:
    return all(math.isclose(x, y, abs_tol=1e-9) for x, y in zip(a, b, strict=True))


def _row(override: Override, gameweek: int, confidence: str | None = None) -> ScoutOverrideRow:
    values = asdict(override) | {"gameweek": gameweek}
    return ScoutOverrideRow(**values, confidence=confidence)


def _override(row: ScoutOverrideRow) -> Override:
    values = asdict(row)
    del values["confidence"]
    return Override(**values)
