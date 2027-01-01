"""Returns against chances: each Footballer's goals and assists over some finished Gameweeks,
beside the expected goals and assists FPL records for them. A Footballer well behind his chances
is one to keep in sight; one well ahead of them may not keep it up. Pure: no model, clock or
network.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from fplbot.prediction.snapshot import GameweekStatsIn

# Expected goals and assists below this are too few chances to read anything into.
MIN_EXPECTED = 1.5
# Returns this close to the chances are as expected.
MIN_DIFFERENCE = 1.0


@dataclass(frozen=True)
class Chances:
    footballer_id: int
    minutes: int = 0
    starts: int = 0
    goals: int = 0
    assists: int = 0
    expected_goals: float = 0.0
    expected_assists: float = 0.0

    @property
    def returns(self) -> int:
        return self.goals + self.assists

    @property
    def expected(self) -> float:
        return self.expected_goals + self.expected_assists

    @property
    def difference(self) -> float:
        """Returns less what his chances were worth: below 0 is behind them."""
        return self.returns - self.expected


def chances(stats: Iterable[GameweekStatsIn], gameweeks: Iterable[int]) -> dict[int, Chances]:
    """Per Footballer, the totals over ``gameweeks``. A row without FPL's expected figures is
    left out whole, so returns and chances always cover the same matches."""
    wanted = set(gameweeks)
    totals: dict[int, Chances] = {}
    for row in stats:
        if row.gameweek not in wanted or row.minutes <= 0:
            continue
        if row.expected_goals is None or row.expected_assists is None:
            continue
        so_far = totals.get(row.footballer_id, Chances(row.footballer_id))
        totals[row.footballer_id] = Chances(
            row.footballer_id,
            so_far.minutes + row.minutes,
            so_far.starts + (row.starts or 0),
            so_far.goals + (row.goals_scored or 0),
            so_far.assists + (row.assists or 0),
            so_far.expected_goals + row.expected_goals,
            so_far.expected_assists + row.expected_assists,
        )
    return totals


def behind(totals: Mapping[int, Chances]) -> list[Chances]:
    """Good chances, little to show for them: the furthest behind first."""
    rows = [
        c for c in totals.values() if c.expected >= MIN_EXPECTED and c.difference <= -MIN_DIFFERENCE
    ]
    return sorted(rows, key=lambda c: (c.difference, c.footballer_id))


def ahead(totals: Mapping[int, Chances]) -> list[Chances]:
    """Returns well beyond the chances: the furthest ahead first."""
    rows = [c for c in totals.values() if c.difference >= MIN_DIFFERENCE]
    return sorted(rows, key=lambda c: (-c.difference, c.footballer_id))


def latest(recorded: Sequence[int], count: int | None) -> list[int]:
    """The latest ``count`` of the Gameweeks with stats (all of them for ``None``)."""
    ordered = sorted(recorded)
    return ordered if count is None else ordered[-count:]
