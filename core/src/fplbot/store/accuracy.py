"""What the reports on the bot's own predictions read (ticket 58): the deadline -90 xP runs and
what was then scored. A Gameweek is scored once it has such a run and stored Footballer stats,
which only a final Gameweek has. Public figures and the bot's own predictions only: nothing
about any Member.
"""

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass

from fplbot.sources.fpl import FplLiveFootballer
from fplbot.store.footballer_stats import FootballerStatsStore
from fplbot.store.xp import XpFixtureRow, XpFootballerRow, XpRunInfo, XpStore


@dataclass(frozen=True)
class DeadlineForecast:
    """One scored Gameweek's deadline run, with that Gameweek's rows, and the season's stats."""

    run: XpRunInfo
    footballers: tuple[XpFootballerRow, ...]
    fixtures: Mapping[int, tuple[XpFixtureRow, ...]]  # by Footballer; none in a blank
    stats: Mapping[int, Mapping[int, FplLiveFootballer]]  # Gameweek -> Footballer -> stats

    @property
    def gameweek(self) -> int:
        return self.run.gameweek

    def points(self, footballer: int) -> int:
        """What he scored in the Gameweek; no row means he didn't play."""
        row = self.stats[self.gameweek].get(footballer)
        return 0 if row is None else row.total_points


class AccuracyReader:
    def __init__(self, *, xp: XpStore, stats: FootballerStatsStore) -> None:
        self._xp = xp
        self._stats = stats

    async def scored_gameweeks(self, season: str) -> list[int]:
        """The Gameweeks that can be scored, in order. Cheap: reads no rows of either."""
        return sorted(await self._runs(season))

    async def forecasts(self, season: str) -> list[DeadlineForecast]:
        """Every scored Gameweek's deadline forecast, in Gameweek order."""
        runs = await self._runs(season)
        if not runs:
            return []
        stats: defaultdict[int, dict[int, FplLiveFootballer]] = defaultdict(dict)
        for gameweek, row in await self._stats.season_stats(season):
            stats[gameweek][row.footballer_id] = row
        forecasts: list[DeadlineForecast] = []
        for gameweek, run in sorted(runs.items()):
            fixtures: defaultdict[int, list[XpFixtureRow]] = defaultdict(list)
            for row in await self._xp.fixtures(run.id, gameweek):
                fixtures[row.footballer_id].append(row)
            forecasts.append(
                DeadlineForecast(
                    run,
                    tuple(await self._xp.footballers(run.id)),
                    {f: tuple(rows) for f, rows in fixtures.items()},
                    stats,
                )
            )
        return forecasts

    async def _runs(self, season: str) -> dict[int, XpRunInfo]:
        """The deadline run of each scorable Gameweek (the latest, if it ran twice)."""
        final = set(await self._stats.gameweeks(season))
        return {
            run.gameweek: run
            for run in await self._xp.runs(season)
            if run.trigger == "deadline" and run.gameweek in final
        }
