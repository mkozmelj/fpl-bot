"""Ticket 53: pure checks of ``advice/bench.py`` that need many Squads or exact rules, beside the
``/bench`` scenarios of ``test_bench.py``."""

import random
from collections import Counter
from collections.abc import Sequence
from itertools import combinations, permutations, product
from math import prod

import pytest

from fplbot.advice.bench import BenchAdvice, bench_advice
from fplbot.advice.outlook import Chip, FixtureOutlook, Outlook

SQUAD = ("GKP",) * 2 + ("DEF",) * 5 + ("MID",) * 5 + ("FWD",) * 3


def footballer(footballer_id: int, position: str, xp: float, start: float = 0.9) -> Outlook:
    return Outlook(footballer_id, position, footballer_id <= 11, (FixtureOutlook(1, start, xp),))


def legal(xi: tuple[Outlook, ...]) -> bool:
    count = Counter(f.position for f in xi)
    return (
        len(xi) == 11
        and count["GKP"] == 1
        and 3 <= count["DEF"] <= 5
        and 2 <= count["MID"] <= 5
        and 1 <= count["FWD"] <= 3
    )


def test_the_xi_is_legal_and_has_the_most_xp_of_all_legal_xis() -> None:
    rng = random.Random(53)  # noqa: S311 (repeatable, not secret)
    for _ in range(60):
        squad = [
            # Few distinct values, so ties and blanks are common.
            footballer(i, position, rng.choice((0.0, 1.0, 2.5, rng.uniform(0, 8))))
            for i, position in enumerate(SQUAD, start=1)
        ]
        best = max(sum(f.xp for f in xi) for xi in combinations(squad, 11) if legal(xi))

        advice = bench_advice(squad)

        assert advice is not None
        assert legal(advice.xi)
        assert abs(advice.xi_xp - best) < 1e-9
        benched = [advice.sub_goalkeeper, *advice.subs]
        assert advice.sub_goalkeeper.outlook.position == "GKP"
        assert {f.footballer_id for f in advice.xi} | {
            s.outlook.footballer_id for s in benched
        } == {f.footballer_id for f in squad}


def chance_needed(advice: BenchAdvice, place: int) -> float:
    """P(needed) of the outfield sub in ``place``, the long way: every way the ten outfield
    starters and the subs ahead can turn out, trying every starter each sub could replace."""
    starters = advice.xi[1:]
    subs = [s.outlook for s in advice.subs[: place + 1]]
    total = 0.0
    people = [*starters, *subs[:-1]]
    for plays in product((True, False), repeat=len(people)):
        chance = prod(
            f.start_probability if on else 1 - f.start_probability
            for f, on in zip(people, plays, strict=True)
        )
        absent = [i for i, on in enumerate(plays[: len(starters)]) if not on]
        on: list[Outlook] = []
        for sub, played in zip(subs[:-1], plays[len(starters) :], strict=True):
            if played and replaceable(starters, absent, [*on, sub]):
                on.append(sub)
        if replaceable(starters, absent, [*on, subs[-1]]):
            total += chance
    return total


def replaceable(starters: Sequence[Outlook], absent: list[int], subs: list[Outlook]) -> bool:
    for places in permutations(absent, len(subs)):
        lineup = list(starters)
        for place, sub in zip(places, subs, strict=True):
            lineup[place] = sub
        count = Counter(f.position for f in lineup)
        if count["DEF"] >= 3 and count["MID"] >= 2 and count["FWD"] >= 1:
            return True
    return False


def test_p_needed_matches_working_through_every_turnout() -> None:
    rng = random.Random(21)  # noqa: S311
    for _ in range(8):
        advice = bench_advice(
            [
                footballer(i, position, rng.uniform(0, 8), rng.choice((0.0, 0.3, 0.66, 0.9, 1.0)))
                for i, position in enumerate(SQUAD, start=1)
            ]
        )
        assert advice is not None
        for place, sub in enumerate(advice.subs):
            assert sub.p_needed == pytest.approx(chance_needed(advice, place))
        assert advice.sub_goalkeeper.p_needed == pytest.approx(1 - advice.xi[0].start_probability)


def line_up(**start: float) -> BenchAdvice:
    """A Squad whose XI is 3-5-2: footballers 3-5 in defence, 8-12 in midfield, 13 and 14 up
    front, with 6 and 7 (DEF) and 15 (FWD) on the bench. ``start``: start probabilities by
    ``f<id>``, 0.9 otherwise."""
    benched = {2, 6, 7, 15}
    advice = bench_advice(
        [
            footballer(i, position, 1.0 if i in benched else 5.0, start.get(f"f{i}", 0.9))
            for i, position in enumerate(SQUAD, start=1)
        ]
    )
    assert advice is not None
    assert advice.formation == (3, 5, 2)
    return advice


def warned(advice: BenchAdvice) -> tuple[set[int], set[int], int]:
    if advice.warning is None:
        return set(), set(), 0
    return (
        {f.footballer_id for f in advice.warning.uncovered},
        {f.footballer_id for f in advice.warning.short},
        advice.warning.short_covered,
    )


# (start probabilities, uncovered, short, how many of the short can be replaced)
WARNING_CASES: list[tuple[dict[str, float], set[int], set[int], int]] = [
    ({}, set(), set(), 0),
    # A likely-blank starter a sub can replace; 0.5 is not likely to blank.
    ({"f3": 0.2}, set(), set(), 0),
    ({"f3": 0.5, "f6": 0.0, "f7": 0.0}, set(), set(), 0),
    # Only a defender can replace one of three defenders.
    ({"f3": 0.49, "f6": 0.2, "f7": 0.0}, {3}, set(), 0),
    ({"f3": 0.2, "f6": 0.2, "f7": 0.5}, set(), set(), 0),
    # The forward can replace a midfielder.
    ({"f8": 0.2, "f6": 0.0, "f7": 0.0}, set(), set(), 0),
    ({"f8": 0.2, "f6": 0.0, "f7": 0.0, "f15": 0.2}, {8}, set(), 0),
    # Two defenders and one defender to replace them.
    ({"f3": 0.2, "f4": 0.2, "f6": 0.2}, set(), {3, 4}, 1),
    # Four starters and three subs.
    ({"f8": 0.2, "f9": 0.2, "f10": 0.2, "f11": 0.2}, set(), {8, 9, 10, 11}, 3),
    # The goalkeeper needs the sub goalkeeper.
    ({"f1": 0.2, "f2": 0.2}, {1}, set(), 0),
    ({"f2": 0.0}, set(), set(), 0),
]


@pytest.mark.parametrize(("start", "uncovered", "short", "covered"), WARNING_CASES)
def test_a_warning_is_due_only_when_legal_autosubs_cannot_cover_the_likely_blanks(
    start: dict[str, float], uncovered: set[int], short: set[int], covered: int
) -> None:
    # Equal xP: between goalkeepers the likelier starter is picked.
    assert warned(line_up(**start)) == (uncovered, short, covered)


def test_under_bench_boost_the_bench_is_ordered_as_starters_are() -> None:
    squad = [
        footballer(i, position, 8.0 - i / 2, 0.1 if i == 3 else 0.9)
        for i, position in enumerate(SQUAD, start=1)
    ]

    advice = bench_advice(squad, chip=Chip.BENCH_BOOST)

    assert advice is not None
    assert [s.outlook.xp for s in advice.subs] == sorted(
        (s.outlook.xp for s in advice.subs), reverse=True
    )
    assert [s.p_needed for s in (advice.sub_goalkeeper, *advice.subs)] == [None] * 4
    assert advice.warning is None


def test_there_is_no_advice_when_a_position_is_unknown() -> None:
    squad = [footballer(i, position, 1.0) for i, position in enumerate(SQUAD, start=1)]
    squad[4] = Outlook(5, None, True, ())

    assert bench_advice(squad) is None
