"""One Footballer in the Gameweek being advised on: what captain and bench advice read (spec 43,
"Captain and bench"). Pure: built from the xP table and the Member's Squad."""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from math import prod

from fplbot.prediction.xp_table import XpTable


class Chip(StrEnum):
    """The Chip the advice assumes is active, by FPL's name. Phase 2 always passes ``NONE``."""

    NONE = "none"
    TRIPLE_CAPTAIN = "3xc"
    BENCH_BOOST = "bboost"


@dataclass(frozen=True)
class FixtureOutlook:
    fixture_id: int
    start_probability: float
    xp: float


@dataclass(frozen=True)
class Outlook:
    footballer_id: int
    position: str | None  # GKP, DEF, MID or FWD
    starter: bool  # in the XI of the Squad the advice is based on
    fixtures: tuple[FixtureOutlook, ...]  # none in a blank Gameweek, two in a double

    @property
    def xp(self) -> float:
        return sum(f.xp for f in self.fixtures)

    @property
    def start_probability(self) -> float:
        """The chance of starting at least one of the Gameweek's fixtures (0 in a blank)."""
        return 1 - prod(1 - f.start_probability for f in self.fixtures)

    def shares_a_match_with(self, other: Outlook) -> bool:
        return not {f.fixture_id for f in self.fixtures}.isdisjoint(
            f.fixture_id for f in other.fixtures
        )


def outlooks(
    table: XpTable, gameweek: int, squad: Iterable[tuple[int, str | None, bool]]
) -> list[Outlook]:
    """``squad``: (Footballer ID, position, in the XI). A Footballer the table has no fixture for
    (a blank, or he joined FPL after the run) has none and 0 xP."""
    return [
        Outlook(
            footballer,
            position,
            starter,
            tuple(
                FixtureOutlook(row.fixture_id, row.start_probability, row.xp)
                for row in table.fixtures_of(footballer)
                if row.gameweek == gameweek
            ),
        )
        for footballer, position, starter in squad
    ]
