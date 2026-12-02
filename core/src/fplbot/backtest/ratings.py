"""Where team ratings plug into the backtest.

The Core model reads each fixture's expected goals from the snapshot (``FixtureIn.*_expected_
goals``). A ``TeamRatings`` fills them from a ``SeasonView``, which holds only results over before
the deadline and finished Gameweeks' FPL stats, so a fit plugged in here cannot see the future.

``FittedRatings`` is the production fit (ticket 46): the same evidence the daily odds job builds
(``prediction.match_evidence``: football-data.co.uk scores, closing odds and match xG, plus FPL
xG per club and Gameweek) and the same ``prediction.team_ratings.team_strength``, fitted as of the
deadline.
"""

from dataclasses import replace
from typing import Protocol

from fplbot.backtest.season import SeasonView
from fplbot.prediction.match_evidence import match_evidence
from fplbot.prediction.settings import DEFAULT_RATING_SETTINGS, RatingSettings
from fplbot.prediction.snapshot import FixtureIn
from fplbot.prediction.team_ratings import ScheduledFixture, team_strength
from fplbot.store.reference import FixtureInfo


class TeamRatings(Protocol):
    @property
    def description(self) -> str:
        """One line for the report: which ratings the Core model ran with."""
        ...

    def rate(self, view: SeasonView) -> tuple[FixtureIn, ...]:
        """Every fixture of ``view.fixtures`` (past and upcoming), with expected goals fitted
        from what ``view`` holds and nothing else."""
        ...


class FittedRatings:
    description = (
        "ticket 46's fit (`prediction/team_ratings.py`) from football-data.co.uk results and "
        "closing odds plus FPL xG, refitted at every deadline"
    )

    def __init__(self, settings: RatingSettings = DEFAULT_RATING_SETTINGS) -> None:
        self.settings = settings

    def rate(self, view: SeasonView) -> tuple[FixtureIn, ...]:
        fixtures = [
            FixtureInfo(
                id=f.id,
                gameweek=f.gameweek,
                kickoff=f.kickoff,
                home_club_id=f.home_club_id,
                away_club_id=f.away_club_id,
                finished=f.gameweek < view.gameweek,
                home_score=None,  # FPL's scores are not in the view; the CSV has them
                away_score=None,
            )
            for f in view.fixtures
        ]
        evidence = match_evidence(view.matches, view.clubs, fixtures, view.club_expected_goals)
        strength = team_strength(
            view.clubs,
            evidence,
            [ScheduledFixture(f.id, f.home_club_id, f.away_club_id) for f in view.fixtures],
            view.deadline,
            self.settings,
        )
        return tuple(
            replace(
                f,
                home_expected_goals=(goals := strength.fixture(f.id)).home_expected_goals,
                away_expected_goals=goals.away_expected_goals,
            )
            for f in view.fixtures
        )


FITTED_RATINGS: TeamRatings = FittedRatings()
