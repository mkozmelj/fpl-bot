"""The Baseline (spec 43): FPL's ``ep_next`` rescaled, blended with a last-5 average, in the
Core model's table shape. Same pure-function seam as ``test_xp_model.py``.
"""

import pytest

from fplbot.prediction.baseline import baseline_xp
from fplbot.prediction.snapshot import FixtureIn, FootballerIn, GameweekStatsIn, Override
from tests.test_xp_model import ONE_FIXTURE, snapshot


def points(footballer_id: int, by_gameweek: dict[int, int]) -> list[GameweekStatsIn]:
    """FPL fields only: points and minutes, nothing the Core model's rates read."""
    return [
        GameweekStatsIn(footballer_id=footballer_id, gameweek=gw, total_points=p, minutes=90)
        for gw, p in by_gameweek.items()
    ]


LAST_5_AT_2 = {1: 12, 2: 12, 3: 12, 4: 12, 5: 12, 6: 2, 7: 3, 8: 1, 9: 2, 10: 2}


def test_the_baseline_blends_ep_next_with_the_last_5_average() -> None:
    mid = FootballerIn(id=7, club_id=1, position="MID", ep_next=6.0)
    table = baseline_xp(snapshot([mid], ONE_FIXTURE, points(7, LAST_5_AT_2)), ())

    # Half ep_next (6.0), half the average over Gameweeks 6-10 (2.0).
    assert table.gameweek(7, 11).xp == pytest.approx(4.0)


def test_the_baseline_has_the_core_shape_and_runs_on_fpl_fields_only() -> None:
    footballers = [
        FootballerIn(id=7, club_id=1, position="MID", ep_next=6.0),
        FootballerIn(id=8, club_id=2, position="DEF"),  # no ep_next
    ]
    upcoming = [
        FixtureIn(id=111, gameweek=11, home_club_id=1, away_club_id=2),
        FixtureIn(id=112, gameweek=11, home_club_id=3, away_club_id=1),
        FixtureIn(id=131, gameweek=13, home_club_id=1, away_club_id=2),
    ]
    table = baseline_xp(
        snapshot(footballers, upcoming, points(7, LAST_5_AT_2) + points(8, LAST_5_AT_2)), ()
    )

    assert table.model == "baseline"
    assert table.gameweeks == (11, 12, 13, 14, 15)
    assert [(r.footballer_id, r.gameweek) for r in table.by_gameweek] == [
        (f, gw) for f in (7, 8) for gw in (11, 12, 13, 14, 15)
    ]
    # A double sums its fixtures, a blank gives 0.
    assert [r.fixture_id for r in table.fixtures_of(7)] == [111, 112, 131]
    assert table.gameweek(7, 11).xp == pytest.approx(sum(r.xp for r in table.fixtures_of(7)[:2]))
    assert table.gameweek(7, 12).xp == 0
    assert table.gameweek(8, 13).xp == pytest.approx(2.0)  # the last-5 average alone
    assert table.gameweek(7, 11).xmins > 0
    assert table.decayed[8] == pytest.approx(2.0 + 0.85**2 * 2.0)


def test_the_baseline_follows_news_and_overrides() -> None:
    footballers = [
        FootballerIn(id=7, club_id=1, position="MID", ep_next=6.0),
        FootballerIn(id=8, club_id=1, position="MID", status="i", chance_of_playing_next_round=0),
    ]
    table = baseline_xp(
        snapshot(footballers, ONE_FIXTURE, points(7, LAST_5_AT_2) + points(8, LAST_5_AT_2)),
        (Override(footballer_id=7, minutes_if_started=0),),
    )

    assert table.gameweek(7, 11).xp == 0
    assert table.gameweek(8, 11).xp == 0


def test_a_past_gameweek_without_any_stats_is_not_evidence() -> None:
    # Between a deadline and gw_final the Gameweek has fixtures but no stored stats: it must not
    # count as one nobody played (ticket 49).
    mid = FootballerIn(id=7, club_id=1, position="MID")
    finished = {gw: 4 for gw in range(1, 10)}
    table = baseline_xp(snapshot([mid], ONE_FIXTURE, points(7, finished)), ())
    everyone_played = baseline_xp(snapshot([mid], ONE_FIXTURE, points(7, finished | {10: 4})), ())

    assert table.gameweek(7, 11).xp == pytest.approx(4.0)
    assert table.fixtures_of(7)[0].start_probability == pytest.approx(
        everyone_played.fixtures_of(7)[0].start_probability, abs=0.02
    )
