"""Ticket 54: FPL's templated news text read into Scout overrides (pure, ``prediction/scout.py``).

The strings in ``RECORDED`` are real ``news``/``status`` pairs from a ``bootstrap-static``
recorded on 4 Aug 2026, before GW1 of 2026-27. The club here plays once a Gameweek, on 22 Aug,
29 Aug, 5 Sep, 12 Sep and 19 Sep.
"""

from datetime import UTC, datetime

import pytest

from fplbot.prediction.scoring import scoring_rules_for
from fplbot.prediction.scout import Leftover, ScoutReading, read_news
from fplbot.prediction.snapshot import FixtureIn, FootballerIn, Snapshot

FOOTBALLER, CLUB = 7, 1
KICKOFFS = {
    1: datetime(2026, 8, 22, 14, tzinfo=UTC),
    2: datetime(2026, 8, 29, 14, tzinfo=UTC),
    3: datetime(2026, 9, 5, 14, tzinfo=UTC),
    4: datetime(2026, 9, 12, 14, tzinfo=UTC),
    5: datetime(2026, 9, 19, 14, tzinfo=UTC),
}


def fixture(fixture_id: int, gameweek: int, kickoff: datetime) -> FixtureIn:
    return FixtureIn(fixture_id, gameweek, CLUB, 2, kickoff)


def read(news: str, status: str, *extra: FixtureIn, next_gameweek: int = 1) -> ScoutReading:
    footballer = FootballerIn(FOOTBALLER, CLUB, "MID", status=status, news=news)
    fixtures = (*(fixture(gw, gw, at) for gw, at in KICKOFFS.items()), *extra)
    return read_news(
        Snapshot(
            season="2026-27",
            next_gameweek=next_gameweek,
            scoring=scoring_rules_for("2026-27"),
            footballers=(footballer,),
            fixtures=fixtures,
        )
    )


def availability(reading: ScoutReading) -> dict[int, float]:
    """The share of his usual start probability each overridden Gameweek leaves him."""
    assert reading.leftovers == ()
    result: dict[int, float] = {}
    for override in reading.overrides:
        assert override.footballer_id == FOOTBALLER
        assert override.gameweek is not None
        assert override.availability is not None
        result[override.gameweek] = override.availability
    return result


OUT = {1: 0.0, 2: 0.0, 3: 0.0, 4: 0.0, 5: 0.0}
RECORDED: list[tuple[str, str, dict[int, float]]] = [
    # A percentage speaks about the next Gameweek only.
    ("Knee injury - 75% chance of playing", "d", {1: 0.75}),
    ("Ankle injury - 75% chance of playing", "d", {1: 0.75}),
    ("Unspecified injury - 75% chance of playing", "d", {1: 0.75}),
    ("Muscle injury - 75% chance of playing", "d", {1: 0.75}),
    ("Achilles injury - Unknown return date", "i", OUT),
    ("Muscular injury - Unknown return date", "i", OUT),
    ("Unspecified injury - Unknown return date", "i", OUT),
    # Out until the date; the first Gameweek back counts half.
    ("Groin injury - Expected back 21 Aug", "i", {1: 0.5, 2: 1.0, 3: 1.0, 4: 1.0, 5: 1.0}),
    ("Hamstring injury - Expected back 23 Aug", "i", {1: 0.0, 2: 0.5, 3: 1.0, 4: 1.0, 5: 1.0}),
    ("Leg injury - Expected back 30 Aug", "i", {1: 0.0, 2: 0.0, 3: 0.5, 4: 1.0, 5: 1.0}),
    ("Ankle injury - Expected back 10 Oct", "i", OUT),
    # A ban ends on its date: fully available from then.
    ("Suspended until 29 Aug", "s", {1: 0.0, 2: 1.0, 3: 1.0, 4: 1.0, 5: 1.0}),
    ("Suspended until 6 Sep", "s", {1: 0.0, 2: 0.0, 3: 0.0, 4: 1.0, 5: 1.0}),
    # Loans and departures.
    ("Has joined Grimsby Town on loan for the rest of the season", "u", OUT),
    ("Has joined Sheffield Wednesday on loan for the rest of the season", "u", OUT),
    ("Has joined New England Revolution permanently", "u", OUT),
    ("has departed the club as a free agent.", "u", OUT),
    ("has returned to Getafe CF", "u", OUT),
]


@pytest.mark.parametrize(("news", "status", "expected"), RECORDED)
def test_recorded_fpl_news(news: str, status: str, expected: dict[int, float]) -> None:
    assert availability(read(news, status)) == expected


@pytest.mark.parametrize(
    ("news", "status"),
    [
        ("Knee injury - being assessed", "d"),
        ("Lacking match fitness", "d"),
        ("Suspended until further notice", "s"),
        ("Hamstring injury - Expected back 31 Nov", "i"),  # no such day
        ("Has joined Lyon on loan until January", "u"),
        ("Has returned to training", "d"),  # not a departure: he is still in the game
    ],
)
def test_unknown_wording_is_a_leftover(news: str, status: str) -> None:
    reading = read(news, status)

    assert reading.overrides == ()
    assert reading.leftovers == (Leftover(FOOTBALLER, status, news),)


def test_a_footballer_without_news_gives_nothing() -> None:
    assert read("", "a") == ScoutReading((), ())


def test_a_return_between_a_double_gameweeks_matches_counts_the_matches_left() -> None:
    midweek = fixture(20, 2, datetime(2026, 9, 1, 19, tzinfo=UTC))

    suspended = availability(read("Suspended until 31 Aug", "s", midweek))
    injured = availability(read("Knee injury - Expected back 31 Aug", "i", midweek))

    assert suspended == {1: 0.0, 2: 0.5, 3: 1.0, 4: 1.0, 5: 1.0}
    assert injured == {1: 0.0, 2: 0.25, 3: 1.0, 4: 1.0, 5: 1.0}


def test_a_date_after_new_year_is_in_the_seasons_second_year() -> None:
    assert availability(read("Knee injury - Expected back 2 Jan", "i")) == OUT
