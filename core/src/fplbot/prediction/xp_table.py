"""The xP model's output: per Footballer, per Gameweek, per fixture xP and xMins over the horizon,
plus the decayed horizon sum (stored for Phase 3, not shown). The Core model and the Baseline
both return this shape.
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Literal

type ModelName = Literal["core", "baseline"]


@dataclass(frozen=True)
class PointComponents:
    """Where a fixture's xP comes from (Core only)."""

    appearance: float
    goals: float
    assists: float
    clean_sheet: float
    goals_conceded: float
    saves: float
    bonus: float
    defensive_contribution: float
    cards: float

    @property
    def total(self) -> float:
        return (
            self.appearance
            + self.goals
            + self.assists
            + self.clean_sheet
            + self.goals_conceded
            + self.saves
            + self.bonus
            + self.defensive_contribution
            + self.cards
        )


@dataclass(frozen=True)
class FixtureXp:
    footballer_id: int
    gameweek: int
    fixture_id: int
    start_probability: float
    xmins: float  # start probability x minutes if started
    xp: float
    components: PointComponents | None  # None for the Baseline


@dataclass(frozen=True)
class GameweekXp:
    """A Footballer's Gameweek: per-fixture rows summed, 0 in a blank Gameweek."""

    footballer_id: int
    gameweek: int
    xp: float
    xmins: float


@dataclass(frozen=True)
class XpTable:
    model: ModelName
    gameweeks: tuple[int, ...]  # the horizon, next Gameweek first
    fixtures: tuple[FixtureXp, ...]  # sorted by Footballer, Gameweek, fixture
    by_gameweek: tuple[GameweekXp, ...]  # every Footballer x horizon Gameweek
    decayed: Mapping[int, float]  # Footballer ID -> sum of decay**i x Gameweek xP
    _gameweeks: dict[tuple[int, int], GameweekXp] = field(init=False, repr=False, compare=False)
    _fixtures: dict[int, tuple[FixtureXp, ...]] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        by_footballer: defaultdict[int, list[FixtureXp]] = defaultdict(list)
        for row in self.fixtures:
            by_footballer[row.footballer_id].append(row)
        object.__setattr__(
            self, "_gameweeks", {(r.footballer_id, r.gameweek): r for r in self.by_gameweek}
        )
        object.__setattr__(self, "_fixtures", {f: tuple(rows) for f, rows in by_footballer.items()})

    def gameweek(self, footballer_id: int, gameweek: int) -> GameweekXp:
        """A Footballer's xP and xMins in one horizon Gameweek (0 when he blanks)."""
        return self._gameweeks[footballer_id, gameweek]

    def fixtures_of(self, footballer_id: int) -> tuple[FixtureXp, ...]:
        """A Footballer's per-fixture rows over the horizon, in order."""
        return self._fixtures.get(footballer_id, ())


def assemble(
    model: ModelName,
    gameweeks: tuple[int, ...],
    footballer_ids: Iterable[int],
    fixtures: Iterable[FixtureXp],
    decay: float,
) -> XpTable:
    rows = tuple(sorted(fixtures, key=lambda r: (r.footballer_id, r.gameweek, r.fixture_id)))
    xp: defaultdict[tuple[int, int], float] = defaultdict(float)
    xmins: defaultdict[tuple[int, int], float] = defaultdict(float)
    for row in rows:
        xp[row.footballer_id, row.gameweek] += row.xp
        xmins[row.footballer_id, row.gameweek] += row.xmins
    ids = sorted(set(footballer_ids))
    by_gameweek = tuple(
        GameweekXp(f, gw, xp.get((f, gw), 0.0), xmins.get((f, gw), 0.0))
        for f in ids
        for gw in gameweeks
    )
    decayed = {
        f: sum(decay**i * xp.get((f, gw), 0.0) for i, gw in enumerate(gameweeks)) for f in ids
    }
    return XpTable(model, gameweeks, rows, by_gameweek, decayed)
