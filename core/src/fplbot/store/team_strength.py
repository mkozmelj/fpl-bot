"""Team strength runs (ticket 46): club ratings and per-fixture expected goals, kept per season.

Each successful daily fetch stores one run; the latest run of a season is the one in use, so if
football-data.co.uk is down the last ratings simply stay current. Older runs are pruned (the
latest ``RUNS_KEPT`` stay, for a look back over the past week). Only derived aggregates are
stored, never anything from the raw CSV.
"""

from collections.abc import Mapping
from datetime import datetime

from sqlalchemy import delete, insert, select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from fplbot.store.schema import FixtureExpectedGoals, TeamRating, TeamStrengthRun

RUNS_KEPT = 7


class TeamStrengthStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def save(
        self,
        season: str,
        at: datetime,
        *,
        base: float,
        home_advantage: float,
        matches: int,
        ratings: Mapping[int, tuple[float, float]],
        expected_goals: Mapping[int, tuple[float, float]],
    ) -> None:
        """Store a run as ``season``'s latest and prune old runs, in one go. ``ratings`` is
        ``{club id: (attack, defence)}``, ``expected_goals`` ``{fixture id: (home, away)}``."""
        async with self._sessions.begin() as session:
            run_id = await session.scalar(
                insert(TeamStrengthRun)
                .values(
                    season=season,
                    computed_at=at,
                    base=base,
                    home_advantage=home_advantage,
                    matches=matches,
                )
                .returning(TeamStrengthRun.id)
            )
            rating_rows = [
                {"run_id": run_id, "season": season, "club_id": club, "attack": a, "defence": d}
                for club, (a, d) in sorted(ratings.items())
            ]
            if rating_rows:
                await session.execute(insert(TeamRating), rating_rows)
            goal_rows = [
                {
                    "run_id": run_id,
                    "season": season,
                    "fixture_id": fixture,
                    "home_expected_goals": home,
                    "away_expected_goals": away,
                }
                for fixture, (home, away) in sorted(expected_goals.items())
            ]
            if goal_rows:
                await session.execute(insert(FixtureExpectedGoals), goal_rows)
            kept = select(TeamStrengthRun.id).order_by(TeamStrengthRun.id.desc()).limit(RUNS_KEPT)
            await session.execute(delete(TeamStrengthRun).where(TeamStrengthRun.id.not_in(kept)))

    async def fixture_expected_goals(self, season: str) -> dict[int, tuple[float, float]]:
        """``{fixture id: (home, away) expected goals}`` from ``season``'s latest run; empty
        before the first run."""
        async with self._sessions() as session:
            latest = await session.scalar(
                select(TeamStrengthRun.id)
                .where(TeamStrengthRun.season == season)
                .order_by(TeamStrengthRun.id.desc())
                .limit(1)
            )
            if latest is None:
                return {}
            rows = await session.execute(
                select(
                    FixtureExpectedGoals.fixture_id,
                    FixtureExpectedGoals.home_expected_goals,
                    FixtureExpectedGoals.away_expected_goals,
                ).where(FixtureExpectedGoals.run_id == latest)
            )
            return {fixture: (home, away) for fixture, home, away in rows.tuples()}
