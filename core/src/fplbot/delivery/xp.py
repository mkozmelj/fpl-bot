"""Reading the stored xP tables: how advice gets predictions (tickets 50 on).

``XpReader.current(season)`` is the season's current run as the model in use sees it, rebuilt
into the model's own ``XpTable``. Only the xP job writes runs; if it fails, the previous run
stays current, so check that the table covers the Gameweek you advise on
(``CurrentXp.covers``).

Advice for a Member reads ``for_member`` or ``in_gameweek``: the same run, with the Footballers
the Member's ``/note`` overlay changes replaced in the advised Gameweek (ticket 57).
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, fields, replace
from typing import NamedTuple, Protocol

from fplbot.prediction.settings import DEFAULT_SETTINGS, MODEL_IN_USE
from fplbot.prediction.xp_table import (
    FixtureXp,
    ModelName,
    PointComponents,
    XpTable,
    assemble,
)
from fplbot.store.xp import XpFixtureRow, XpFootballerRow, XpRunInfo, XpStore

_COMPONENTS = tuple(f.name for f in fields(PointComponents))


class _Columns(NamedTuple):
    """Where a stored run keeps one model's figures."""

    xp: Callable[[XpFixtureRow], float]
    decayed: Callable[[XpFootballerRow], float]
    has_components: bool


def _core_xp(row: XpFixtureRow) -> float:
    return row.core_xp


def _core_decayed(row: XpFootballerRow) -> float:
    return row.core_decayed


def _baseline_xp(row: XpFixtureRow) -> float:
    return row.baseline_xp


def _baseline_decayed(row: XpFootballerRow) -> float:
    return row.baseline_decayed


_STORED: Mapping[ModelName, _Columns] = {
    "core": _Columns(_core_xp, _core_decayed, has_components=True),
    "baseline": _Columns(_baseline_xp, _baseline_decayed, has_components=False),
}


def stored_xp(row: XpFixtureRow, model: ModelName) -> float:
    """``model``'s xP in a stored fixture row."""
    return _STORED[model].xp(row)


@dataclass(frozen=True)
class CurrentXp:
    run: XpRunInfo
    table: XpTable  # of ``model``
    # The Member's ``/note`` overlay: None, none to apply; False, it couldn't be applied.
    notes_applied: bool | None = None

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
    notes_applied: bool | None = None  # as ``CurrentXp.notes_applied``


@dataclass(frozen=True)
class OwnXp:
    """What a Member's notes change in one Gameweek: the Footballers, and the model's table
    with the overlay applied (None: it couldn't be worked out)."""

    footballers: frozenset[int]
    table: XpTable | None


class MemberOverlay(Protocol):
    async def own_xp(
        self, member_number: int, season: str, gameweek: int, model: ModelName
    ) -> OwnXp | None: ...


class XpReader:
    def __init__(self, store: XpStore, model_in_use: ModelName = MODEL_IN_USE) -> None:
        self._store = store
        self.model_in_use: ModelName = model_in_use
        self.member_overlay: MemberOverlay | None = None  # set by the composition root

    async def current(self, season: str) -> CurrentXp | None:
        """The current run with the model in use's table; ``None`` before the first run."""
        run = await self._store.current_run(season)
        if run is None:
            return None
        return CurrentXp(run, await self.table(run, self.model_in_use))

    async def for_member(self, member_number: int, season: str, gameweek: int) -> CurrentXp | None:
        """``current``, with the Member's notes for ``gameweek`` applied to it."""
        current = await self.current(season)
        if current is None or self.member_overlay is None or not current.covers(gameweek):
            return current
        own = await self.member_overlay.own_xp(member_number, season, gameweek, current.model)
        if own is None:
            return current
        if own.table is None:
            return replace(current, notes_applied=False)
        table = _overlaid(current.table, own.table, own.footballers, gameweek)
        return replace(current, table=table, notes_applied=True)

    async def in_gameweek(
        self, member_number: int, season: str, gameweek: int | None
    ) -> NextXp | None:
        """The Member's xP in ``gameweek``; ``None`` without a Gameweek, before the first run,
        or if the current run doesn't cover it."""
        if gameweek is None:
            return None
        current = await self.for_member(member_number, season, gameweek)
        if current is None or not current.covers(gameweek):
            return None
        return NextXp(current.model, current.xp_in(gameweek), current.notes_applied)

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
        decayed = {f.footballer_id: _STORED[model].decayed(f) for f in footballers}
        return replace(table, decayed=decayed)


def _overlaid(shared: XpTable, own: XpTable, footballers: frozenset[int], gameweek: int) -> XpTable:
    """``shared`` with ``footballers``' rows of ``gameweek`` taken from ``own``."""
    known = {r.footballer_id for r in shared.by_gameweek}
    changed = footballers & known

    def replaced(row: FixtureXp) -> bool:
        return row.gameweek == gameweek and row.footballer_id in changed

    rows = [r for r in shared.fixtures if not replaced(r)]
    rows += [r for r in own.fixtures if replaced(r)]
    table = assemble(shared.model, shared.gameweeks, known, rows, DEFAULT_SETTINGS.decay)
    return replace(table, decayed=shared.decayed)


def _fixture_xp(row: XpFixtureRow, model: ModelName) -> FixtureXp:
    components = (
        PointComponents(**{name: getattr(row, name) for name in _COMPONENTS})
        if _STORED[model].has_components
        else None
    )
    return FixtureXp(
        footballer_id=row.footballer_id,
        gameweek=row.gameweek,
        fixture_id=row.fixture_id,
        start_probability=row.start_probability,
        xmins=row.xmins,
        xp=stored_xp(row, model),
        components=components,
    )
