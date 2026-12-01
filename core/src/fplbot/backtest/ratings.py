"""Where team ratings plug into the backtest.

The Core model reads each fixture's expected goals from the snapshot (``FixtureIn.*_expected_
goals``). In production ticket 46's fit fills them; in the backtest a ``TeamRatings`` fills them
from a ``SeasonView``, which holds only results over before the deadline and finished
Gameweeks' FPL stats, so a fit plugged in here cannot see the future.

``FLAT_RATINGS`` is the stand-in until ticket 46's fit (``prediction/team_ratings.py``) is wired
in: it leaves every fixture unrated, so the model falls back to the same expected goals for
every side (the league mean, ``XpSettings.fallback_team_goals``).
"""

from typing import Protocol

from fplbot.backtest.season import SeasonView
from fplbot.prediction.snapshot import FixtureIn


class TeamRatings(Protocol):
    @property
    def description(self) -> str:
        """One line for the report: which ratings the Core model ran with."""
        ...

    def rate(self, view: SeasonView) -> tuple[FixtureIn, ...]:
        """Every fixture of ``view.fixtures`` (past and upcoming), with expected goals fitted
        from what ``view`` holds and nothing else."""
        ...


class FlatRatings:
    description = (
        "flat stand-in: every side the same expected goals (ticket 46's fit not wired in yet)"
    )

    def rate(self, view: SeasonView) -> tuple[FixtureIn, ...]:
        return view.fixtures


FLAT_RATINGS: TeamRatings = FlatRatings()
