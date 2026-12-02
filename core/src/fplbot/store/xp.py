"""The xP job's stored runs (ticket 49): the bot's own predictions, per season, not Member data.

Each run holds both models' tables (``xp_footballers``: one row per Footballer;
``xp_fixtures``: one row per Footballer and fixture in the horizon). Saving a run makes it the
season's current one and prunes in the same transaction, so a failed run changes nothing and the
previous run stays current. Kept per season: the latest ``RUNS_KEPT`` runs, plus every
Gameweek's deadline run (for the accuracy reports).

These are plain rows. ``delivery/xp.py`` (``XpReader``) turns them back into the model's
``XpTable``; use that unless you need the rows.
"""

from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any, Literal, cast

from sqlalchemy import delete, insert, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from fplbot.store.schema import XpFixture, XpFootballer, XpRun

RUNS_KEPT = 2

type XpTrigger = Literal["morning", "final", "deadline"]


@dataclass(frozen=True)
class XpRunInfo:
    id: int
    season: str
    gameweek: int  # the first Gameweek predicted: the next deadline's when the run was made
    last_gameweek: int  # the last Gameweek of the horizon
    trigger: XpTrigger
    computed_at: datetime
    model_in_use: str  # "core" or "baseline": the model advice used when the run was stored
    current: bool

    @property
    def gameweeks(self) -> tuple[int, ...]:
        """The Gameweeks predicted, the next one first."""
        return tuple(range(self.gameweek, self.last_gameweek + 1))


@dataclass(frozen=True)
class XpFootballerRow:
    footballer_id: int
    core_decayed: float
    baseline_decayed: float
    ep_next: float | None = None  # stored by deadline runs only


@dataclass(frozen=True)
class XpFixtureRow:
    footballer_id: int
    fixture_id: int
    gameweek: int
    start_probability: float
    xmins: float
    core_xp: float
    baseline_xp: float
    # The Core model's point components.
    appearance: float
    goals: float
    assists: float
    clean_sheet: float
    goals_conceded: float
    saves: float
    bonus: float
    defensive_contribution: float
    cards: float


class XpStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def save(
        self,
        season: str,
        *,
        gameweek: int,
        last_gameweek: int,
        trigger: XpTrigger,
        computed_at: datetime,
        model_in_use: str,
        footballers: Sequence[XpFootballerRow],
        fixtures: Sequence[XpFixtureRow],
    ) -> int:
        """Store a run as ``season``'s current one and prune old runs, all or nothing; return
        its ID. Rows are written in batches."""
        async with self._sessions.begin() as session:
            await session.execute(
                update(XpRun)
                .where(XpRun.season == season, XpRun.is_current)
                .values(is_current=False)
            )
            inserted = await session.execute(
                insert(XpRun)
                .values(
                    season=season,
                    gameweek=gameweek,
                    last_gameweek=last_gameweek,
                    trigger=trigger,
                    computed_at=computed_at,
                    model_in_use=model_in_use,
                    is_current=True,
                )
                .returning(XpRun.id)
            )
            run_id: int = inserted.scalar_one()
            keys = {"run_id": run_id, "season": season}
            if footballers:
                await session.execute(
                    insert(XpFootballer), [{**keys, **asdict(row)} for row in footballers]
                )
            if fixtures:
                await session.execute(
                    insert(XpFixture), [{**keys, **asdict(row)} for row in fixtures]
                )
            latest = (
                select(XpRun.id)
                .where(XpRun.season == season)
                .order_by(XpRun.id.desc())
                .limit(RUNS_KEPT)
            )
            deadline_runs = (
                select(XpRun.id)
                .where(XpRun.season == season, XpRun.trigger == "deadline")
                .distinct(XpRun.gameweek)
                .order_by(XpRun.gameweek, XpRun.id.desc())
            )
            # Their rows go with them (ON DELETE CASCADE).
            await session.execute(
                delete(XpRun).where(
                    XpRun.season == season,
                    XpRun.id.not_in(latest),
                    XpRun.id.not_in(deadline_runs),
                )
            )
            return run_id

    async def runs(self, season: str) -> list[XpRunInfo]:
        """Every stored run of ``season``, oldest first."""
        async with self._sessions() as session:
            rows = await session.scalars(
                select(XpRun).where(XpRun.season == season).order_by(XpRun.id)
            )
            return [_info(row) for row in rows]

    async def current_run(self, season: str) -> XpRunInfo | None:
        """The run advice uses: the last one stored successfully; ``None`` before the first."""
        async with self._sessions() as session:
            row = await session.scalar(
                select(XpRun).where(XpRun.season == season, XpRun.is_current)
            )
            return None if row is None else _info(row)

    async def deadline_run(self, season: str, gameweek: int) -> XpRunInfo | None:
        """``gameweek``'s deadline run (kept all season), if it was made."""
        async with self._sessions() as session:
            row = await session.scalar(
                select(XpRun)
                .where(
                    XpRun.season == season,
                    XpRun.gameweek == gameweek,
                    XpRun.trigger == "deadline",
                )
                .order_by(XpRun.id.desc())
                .limit(1)
            )
            return None if row is None else _info(row)

    async def footballers(self, run_id: int) -> list[XpFootballerRow]:
        async with self._sessions() as session:
            rows = await session.scalars(
                select(XpFootballer)
                .where(XpFootballer.run_id == run_id)
                .order_by(XpFootballer.footballer_id)
            )
            return [_row(XpFootballerRow, row) for row in rows]

    async def fixtures(self, run_id: int, gameweek: int | None = None) -> list[XpFixtureRow]:
        """The run's fixture rows (of ``gameweek`` if given), by Footballer, Gameweek and
        fixture."""
        statement = select(XpFixture).where(XpFixture.run_id == run_id)
        if gameweek is not None:
            statement = statement.where(XpFixture.gameweek == gameweek)
        statement = statement.order_by(
            XpFixture.footballer_id, XpFixture.gameweek, XpFixture.fixture_id
        )
        async with self._sessions() as session:
            rows = await session.scalars(statement)
            return [_row(XpFixtureRow, row) for row in rows]

    async def ep_next(self, season: str, gameweek: int) -> dict[int, float]:
        """FPL's ``ep_next`` for ``gameweek`` as its deadline run saw it, by Footballer; empty
        if that run was not made."""
        async with self._sessions() as session:
            rows = await session.execute(
                select(XpFootballer.footballer_id, XpFootballer.ep_next)
                .join(XpRun, XpRun.id == XpFootballer.run_id)
                .where(
                    XpRun.season == season,
                    XpRun.gameweek == gameweek,
                    XpRun.trigger == "deadline",
                    XpFootballer.ep_next.is_not(None),
                )
                .order_by(XpRun.id)
            )
            return {
                footballer: float(value) for footballer, value in rows.tuples() if value is not None
            }


def _info(row: XpRun) -> XpRunInfo:
    return XpRunInfo(
        id=row.id,
        season=row.season,
        gameweek=row.gameweek,
        last_gameweek=row.last_gameweek,
        trigger=cast(XpTrigger, row.trigger),
        computed_at=row.computed_at,
        model_in_use=row.model_in_use,
        current=row.is_current,
    )


def _row[T](kind: type[T], row: Any) -> T:
    """The dataclass ``kind`` filled from the table row's columns of the same names."""
    return kind(**{name: getattr(row, name) for name in kind.__dataclass_fields__})  # type: ignore[attr-defined]
