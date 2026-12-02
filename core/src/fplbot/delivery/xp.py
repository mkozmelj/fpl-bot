"""Reading the stored xP tables: how advice gets predictions (tickets 50 on).

``XpReader.current(season)`` is the season's current run as the model in use sees it, rebuilt
into the model's own ``XpTable``. Only the xP job writes runs; if it fails, the previous run
stays current, so check that the table covers the Gameweek you advise on
(``CurrentXp.covers``).
"""

from dataclasses import dataclass, fields, replace

from fplbot.prediction.settings import DEFAULT_SETTINGS, MODEL_IN_USE
from fplbot.prediction.xp_table import (
    FixtureXp,
    ModelName,
    PointComponents,
    XpTable,
    assemble,
)
from fplbot.store.xp import XpFixtureRow, XpRunInfo, XpStore

_COMPONENTS = tuple(f.name for f in fields(PointComponents))


@dataclass(frozen=True)
class CurrentXp:
    run: XpRunInfo
    table: XpTable  # of ``model``

    @property
    def model(self) -> ModelName:
        return self.table.model

    def covers(self, gameweek: int) -> bool:
        return gameweek in self.table.gameweeks

    def xp_in(self, gameweek: int) -> dict[int, float]:
        """Each Footballer's xP in ``gameweek`` (doubles summed, 0 in a blank); empty if the run
        doesn't cover it. A Footballer who joined FPL after the run is missing."""
        return {r.footballer_id: r.xp for r in self.table.by_gameweek if r.gameweek == gameweek}


@dataclass(frozen=True)
class NextXp:
    """The model in use's xP in one Gameweek, by Footballer (0 in a blank; a Footballer who
    joined FPL after the run is missing)."""

    model: ModelName
    xp: dict[int, float]


class XpReader:
    def __init__(self, store: XpStore, model_in_use: ModelName = MODEL_IN_USE) -> None:
        self._store = store
        self.model_in_use: ModelName = model_in_use

    async def current(self, season: str) -> CurrentXp | None:
        """The current run with the model in use's table; ``None`` before the first run."""
        run = await self._store.current_run(season)
        if run is None:
            return None
        return CurrentXp(run, await self.table(run, self.model_in_use))

    async def in_gameweek(self, season: str, gameweek: int | None) -> NextXp | None:
        """The current run's xP in ``gameweek``; ``None`` without a Gameweek, before the first
        run, or if the run doesn't cover it."""
        current = await self.current(season)
        if current is None or gameweek is None or not current.covers(gameweek):
            return None
        return NextXp(current.model, current.xp_in(gameweek))

    async def table(self, run: XpRunInfo, model: ModelName) -> XpTable:
        """``model``'s table of a stored run (values to single precision)."""
        footballers = await self._store.footballers(run.id)
        rows = [_fixture_xp(row, model) for row in await self._store.fixtures(run.id)]
        table = assemble(
            model,
            run.gameweeks,
            (f.footballer_id for f in footballers),
            rows,
            DEFAULT_SETTINGS.decay,
        )
        decayed = {
            f.footballer_id: f.core_decayed if model == "core" else f.baseline_decayed
            for f in footballers
        }
        return replace(table, decayed=decayed)


def _fixture_xp(row: XpFixtureRow, model: ModelName) -> FixtureXp:
    components = (
        PointComponents(**{name: getattr(row, name) for name in _COMPONENTS})
        if model == "core"
        else None
    )
    return FixtureXp(
        footballer_id=row.footballer_id,
        gameweek=row.gameweek,
        fixture_id=row.fixture_id,
        start_probability=row.start_probability,
        xmins=row.xmins,
        xp=row.core_xp if model == "core" else row.baseline_xp,
        components=components,
    )
