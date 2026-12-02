"""Builds the xP model's ``Snapshot`` from the store and the in-memory ``bootstrap-static``.

Footballers (with FPL's current news and ``ep_next``) come from ``bootstrap-static``; fixtures,
their expected goals (the latest team-strength run), per-Gameweek stats and prior-season totals
come from the store. Nothing is written.
"""

from dataclasses import asdict, fields
from datetime import timedelta

from fplbot.prediction.scoring import scoring_rules_for
from fplbot.prediction.snapshot import (
    FixtureIn,
    FootballerIn,
    GameweekStatsIn,
    PriorIn,
    Snapshot,
)
from fplbot.sources.fpl import BOOTSTRAP_MAX_AGE, FplSource
from fplbot.store.footballer_stats import FootballerStatsStore
from fplbot.store.priors import Prior, PriorStore
from fplbot.store.reference import ReferenceStore
from fplbot.store.team_strength import TeamStrengthStore

_FOOTBALLER = tuple(f.name for f in fields(FootballerIn))
_STATS = tuple(f.name for f in fields(GameweekStatsIn) if f.name != "gameweek")
_PRIOR = tuple(f.name for f in fields(PriorIn))


class SnapshotBuilder:
    def __init__(
        self,
        *,
        reference: ReferenceStore,
        stats: FootballerStatsStore,
        priors: PriorStore,
        team_strength: TeamStrengthStore,
    ) -> None:
        self._reference = reference
        self._stats = stats
        self._priors = priors
        self._team_strength = team_strength

    async def build(
        self,
        fpl: FplSource,
        season: str,
        next_gameweek: int,
        *,
        max_age: timedelta = BOOTSTRAP_MAX_AGE,
    ) -> Snapshot:
        """``season``'s data for predicting ``next_gameweek`` on. ``bootstrap-static`` is
        refetched only if the copy in memory is older than ``max_age``. Raises ``FplError``."""
        reference = await fpl.reference(max_age)
        expected = await self._team_strength.fixture_expected_goals(season)
        fixtures: list[FixtureIn] = []
        for f in await self._reference.fixtures(season):
            if f.gameweek is None:  # unscheduled: in no Gameweek yet
                continue
            home, away = expected.get(f.id, (None, None))
            fixtures.append(
                FixtureIn(f.id, f.gameweek, f.home_club_id, f.away_club_id, f.kickoff, home, away)
            )
        stats = tuple(
            GameweekStatsIn(gameweek=gameweek, **{name: getattr(row, name) for name in _STATS})
            for gameweek, row in await self._stats.season_stats(season)
        )
        priors = {
            footballer: prior_in(prior, prior.minutes)
            for footballer, prior in (await self._priors.by_footballer(season)).items()
            if prior.minutes is not None
        }
        gameweeks = await self._reference.gameweeks(season)
        return Snapshot(
            season=season,
            next_gameweek=next_gameweek,
            scoring=scoring_rules_for(season),
            footballers=tuple(
                FootballerIn(
                    **{name: value for name, value in asdict(f).items() if name in _FOOTBALLER}
                )
                for f in reference.footballers
            ),
            fixtures=tuple(fixtures),
            stats=stats,
            priors=priors,
            last_gameweek=max((g.id for g in gameweeks), default=next_gameweek),
        )


def prior_in(prior: Prior, minutes: int) -> PriorIn:
    totals = asdict(prior) | {"minutes": minutes}
    return PriorIn(**{name: totals[name] for name in _PRIOR})
