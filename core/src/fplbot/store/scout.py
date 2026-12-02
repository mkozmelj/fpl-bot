"""Scout overrides and the shadow comparison (ticket 54): about Footballers and the bot's own
predictions, never Member data, and kept across seasons.

- ``scout_overrides``: per season, Gameweek, Footballer and source, the override as stored (the
  fields of ``prediction.snapshot.Override``, plus Claude's confidence). A Gameweek's rows stop
  changing once its deadline has passed.
- ``scout_runs``: per season and Gameweek, the counts of the "scout" job (ticket 56) and the day
  it called Claude.
- ``scout_shadow``: per season, Gameweek and Footballer some override moved, the deadline run's
  xMins and xP three ways, and (once the Gameweek is final) what he actually played and scored.
"""

from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, fields
from datetime import date, datetime
from typing import Any, Literal

from sqlalchemy import delete, exists, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as upsert
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from fplbot.store.schema import FootballerGameweekStats, ScoutOverride, ScoutRun, ScoutShadow

type ScoutSource = Literal["regex", "claude"]


@dataclass(frozen=True)
class ScoutOverrideRow:
    footballer_id: int
    gameweek: int
    availability: float | None = None
    start_probability: float | None = None
    minutes_if_started: float | None = None
    start_probability_change: float | None = None
    minutes_change: float | None = None
    confidence: str | None = None  # Claude's "low", "medium" or "high"; None for the regex


@dataclass(frozen=True)
class ScoutRunInfo:
    gameweek: int
    leftovers: int  # changed news lines the regex could not read
    overrides: int  # Claude overrides stored for them


@dataclass(frozen=True)
class ScoutShadowRow:
    """One Footballer's Gameweek (every fixture summed) with no Scout overrides, with the regex
    ones, and with the regex and Claude ones. ``actual_*`` are None until scored."""

    gameweek: int
    footballer_id: int
    model: str  # "core" or "baseline": the model the xP columns come from
    xmins_none: float
    xmins_regex: float
    xmins_claude: float
    xp_none: float
    xp_regex: float
    xp_claude: float
    actual_minutes: int | None = None
    actual_points: int | None = None


class ScoutStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def replace_overrides(
        self,
        season: str,
        source: ScoutSource,
        rows: Sequence[ScoutOverrideRow],
        *,
        first_gameweek: int,
        last_gameweek: int,
    ) -> None:
        """Make ``rows`` the ``source`` overrides of Gameweeks ``first_gameweek`` to
        ``last_gameweek``, all or nothing."""
        async with self._sessions.begin() as session:
            await session.execute(
                delete(ScoutOverride).where(
                    ScoutOverride.season == season,
                    ScoutOverride.source == source,
                    ScoutOverride.gameweek.between(first_gameweek, last_gameweek),
                )
            )
            if rows:
                keys = {"season": season, "source": source}
                await session.execute(insert(ScoutOverride), [keys | asdict(r) for r in rows])

    async def overrides(
        self, season: str, source: ScoutSource, gameweeks: Iterable[int] | None = None
    ) -> list[ScoutOverrideRow]:
        """``source``'s overrides of ``season`` (of ``gameweeks`` if given), by Gameweek and
        Footballer."""
        statement = select(ScoutOverride).where(
            ScoutOverride.season == season, ScoutOverride.source == source
        )
        if gameweeks is not None:
            statement = statement.where(ScoutOverride.gameweek.in_(list(gameweeks)))
        async with self._sessions() as session:
            rows = await session.scalars(
                statement.order_by(ScoutOverride.gameweek, ScoutOverride.footballer_id)
            )
            return [_row(ScoutOverrideRow, row) for row in rows]

    async def save_run(
        self,
        season: str,
        gameweek: int,
        leftovers: int,
        overrides: int,
        *,
        called_on: date | None,
    ) -> None:
        """``called_on``: the UK day Claude was called, if it was."""
        counts = {"leftovers": leftovers, "overrides": overrides, "called_on": called_on}
        async with self._sessions.begin() as session:
            await session.execute(
                upsert(ScoutRun)
                .values(season=season, gameweek=gameweek, **counts)
                .on_conflict_do_update(index_elements=["season", "gameweek"], set_=counts)
            )

    async def latest_run(self, season: str) -> ScoutRunInfo | None:
        """The "scout" job's counts for the latest Gameweek of ``season`` it ran for."""
        async with self._sessions() as session:
            row = await session.scalar(
                select(ScoutRun)
                .where(ScoutRun.season == season)
                .order_by(ScoutRun.gameweek.desc())
                .limit(1)
            )
            return None if row is None else _row(ScoutRunInfo, row)

    async def calls_on(self, day: date) -> int:
        """The "scout" job's calls to Claude on ``day`` (at most one per Gameweek)."""
        async with self._sessions() as session:
            calls = await session.scalar(
                select(func.count()).select_from(ScoutRun).where(ScoutRun.called_on == day)
            )
            return int(calls or 0)

    async def replace_shadow(
        self, season: str, gameweek: int, rows: Sequence[ScoutShadowRow]
    ) -> None:
        """Make ``rows`` the shadow of ``gameweek``, all or nothing."""
        async with self._sessions.begin() as session:
            await session.execute(
                delete(ScoutShadow).where(
                    ScoutShadow.season == season, ScoutShadow.gameweek == gameweek
                )
            )
            if rows:
                await session.execute(
                    insert(ScoutShadow), [{"season": season} | asdict(r) for r in rows]
                )

    async def shadow(self, season: str) -> list[ScoutShadowRow]:
        """Every shadow row of ``season``, by Gameweek and Footballer."""
        async with self._sessions() as session:
            rows = await session.scalars(
                select(ScoutShadow)
                .where(ScoutShadow.season == season)
                .order_by(ScoutShadow.gameweek, ScoutShadow.footballer_id)
            )
            return [_row(ScoutShadowRow, row) for row in rows]

    async def scorable_gameweeks(self, season: str) -> list[int]:
        """Gameweeks with unscored shadow rows whose per-Gameweek stats are stored."""
        stats = exists().where(
            FootballerGameweekStats.season == ScoutShadow.season,
            FootballerGameweekStats.gameweek == ScoutShadow.gameweek,
        )
        async with self._sessions() as session:
            rows = await session.scalars(
                select(ScoutShadow.gameweek)
                .where(ScoutShadow.season == season, ScoutShadow.scored_at.is_(None), stats)
                .distinct()
                .order_by(ScoutShadow.gameweek)
            )
            return list(rows)

    async def score_shadow(self, season: str, gameweek: int, at: datetime) -> int:
        """Fill ``gameweek``'s unscored rows from its stored stats (a Footballer without a row
        played no minutes); the number of rows scored."""

        def actual(column: Any) -> Any:
            found = (
                select(column)
                .where(
                    FootballerGameweekStats.season == ScoutShadow.season,
                    FootballerGameweekStats.gameweek == ScoutShadow.gameweek,
                    FootballerGameweekStats.footballer_id == ScoutShadow.footballer_id,
                )
                .scalar_subquery()
            )
            return func.coalesce(found, 0)

        async with self._sessions.begin() as session:
            scored = await session.execute(
                update(ScoutShadow)
                .where(
                    ScoutShadow.season == season,
                    ScoutShadow.gameweek == gameweek,
                    ScoutShadow.scored_at.is_(None),
                )
                .values(
                    actual_minutes=actual(FootballerGameweekStats.minutes),
                    actual_points=actual(FootballerGameweekStats.total_points),
                    scored_at=at,
                )
                .returning(ScoutShadow.footballer_id)
            )
            return len(scored.all())


def _row[T](kind: type[T], row: Any) -> T:
    """The dataclass ``kind`` filled from the table row's columns of the same names."""
    return kind(**{f.name: getattr(row, f.name) for f in fields(kind)})  # type: ignore[arg-type]
