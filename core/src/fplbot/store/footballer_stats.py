"""Per-Gameweek Footballer stats (ticket 33), kept across seasons: what the xP model reads.

Written once per finished Gameweek from ``event/{gw}/live/`` (``jobs/footballer_stats.py``).
Footballer ids are FPL element ids, renumbered every season, so every read is per ``season``.
"""

from collections.abc import Iterable
from dataclasses import asdict, fields

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from fplbot.sources.fpl import FplLiveFootballer
from fplbot.store.schema import Footballer, FootballerGameweekStats


class FootballerStatsStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def save(
        self, season: str, gameweek: int, footballers: Iterable[FplLiveFootballer]
    ) -> None:
        """Store (or overwrite) every Footballer's stats for ``gameweek``."""
        rows = [{"season": season, "gameweek": gameweek, **asdict(f)} for f in footballers]
        if not rows:
            return
        statement = insert(FootballerGameweekStats).values(rows)
        keys = ("season", "gameweek", "footballer_id")
        updated = {k: statement.excluded[k] for k in rows[0] if k not in keys}
        async with self._sessions.begin() as session:
            await session.execute(
                statement.on_conflict_do_update(index_elements=keys, set_=updated)
            )

    async def gameweeks(self, season: str) -> list[int]:
        """The Gameweeks of ``season`` with stored stats (only final ones are read)."""
        async with self._sessions() as session:
            rows = await session.scalars(
                select(FootballerGameweekStats.gameweek)
                .where(FootballerGameweekStats.season == season)
                .distinct()
                .order_by(FootballerGameweekStats.gameweek)
            )
            return list(rows)

    async def season_stats(self, season: str) -> list[tuple[int, FplLiveFootballer]]:
        """``(gameweek, stats)`` of every stored row of ``season``, by Gameweek and Footballer
        (the xP job's snapshot)."""
        names = tuple(field.name for field in fields(FplLiveFootballer))
        async with self._sessions() as session:
            rows = await session.scalars(
                select(FootballerGameweekStats)
                .where(FootballerGameweekStats.season == season)
                .order_by(FootballerGameweekStats.gameweek, FootballerGameweekStats.footballer_id)
            )
            return [
                (row.gameweek, FplLiveFootballer(**{name: getattr(row, name) for name in names}))
                for row in rows
            ]

    async def club_expected_goals(self, season: str) -> dict[tuple[int, int], float]:
        """``{(gameweek, club id): FPL xG}``: the sum of the expected goals of each club's
        Footballers over each Gameweek with stored stats (a Footballer counts for his current
        club). Footballers without an xG value are left out."""
        async with self._sessions() as session:
            rows = await session.execute(
                select(
                    FootballerGameweekStats.gameweek,
                    Footballer.club_id,
                    func.sum(FootballerGameweekStats.expected_goals),
                )
                .join(
                    Footballer,
                    (Footballer.season == FootballerGameweekStats.season)
                    & (Footballer.id == FootballerGameweekStats.footballer_id),
                )
                .where(
                    FootballerGameweekStats.season == season,
                    FootballerGameweekStats.expected_goals.is_not(None),
                )
                .group_by(FootballerGameweekStats.gameweek, Footballer.club_id)
            )
            return {
                (gameweek, club): float(xg)
                for gameweek, club, xg in rows.tuples()
                if xg is not None
            }
