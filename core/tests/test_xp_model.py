"""The xP model's pure-function seam (spec 43, Testing Decisions): small hand-built snapshots in,
the xP table out. No database, clock or network.
"""

import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from fplbot.prediction.baseline import baseline_xp
from fplbot.prediction.scoring import (
    SCORING_2024_25,
    SCORING_2025_26,
    Position,
    scoring_rules_for,
)
from fplbot.prediction.snapshot import (
    FixtureIn,
    FootballerIn,
    GameweekStatsIn,
    Override,
    PriorIn,
    Snapshot,
)
from fplbot.prediction.xp_model import core_xp
from fplbot.prediction.xp_table import XpTable

NEXT = 11


def regular_starter(
    footballer_id: int, *, gameweeks: range = range(1, NEXT)
) -> list[GameweekStatsIn]:
    """Started and played 90 minutes in every Gameweek of ``gameweeks``."""
    return [
        GameweekStatsIn(
            footballer_id=footballer_id,
            gameweek=gw,
            total_points=5,
            minutes=90,
            starts=1,
            goals_scored=0,
            assists=0,
            expected_goals=0.3,
            expected_assists=0.2,
            saves=0,
            bonus=1,
            defensive_contribution=8,
            yellow_cards=0,
            red_cards=0,
        )
        for gw in gameweeks
    ]


def past_fixtures() -> list[FixtureIn]:
    """Clubs 1 and 2 meet in every finished Gameweek, as do clubs 3 and 4."""
    return [
        fixture
        for gw in range(1, NEXT)
        for fixture in (
            FixtureIn(id=gw * 10 + 1, gameweek=gw, home_club_id=1, away_club_id=2),
            FixtureIn(id=gw * 10 + 2, gameweek=gw, home_club_id=3, away_club_id=4),
        )
    ]


def snapshot(
    footballers: list[FootballerIn],
    upcoming: list[FixtureIn],
    stats: list[GameweekStatsIn],
    **changes: object,
) -> Snapshot:
    base = Snapshot(
        season="2025-26",
        next_gameweek=NEXT,
        scoring=SCORING_2025_26,
        footballers=tuple(footballers),
        fixtures=tuple(past_fixtures() + upcoming),
        stats=tuple(stats),
    )
    return replace(base, **changes)


def test_a_blank_gameweek_gives_0_and_a_double_sums_its_fixtures() -> None:
    mid = FootballerIn(id=7, club_id=1, position="MID")
    upcoming = [
        # GW11: club 1 plays twice, at home to 2 and away at 3. GW12: club 1 blanks.
        FixtureIn(id=111, gameweek=11, home_club_id=1, away_club_id=2),
        FixtureIn(id=112, gameweek=11, home_club_id=3, away_club_id=1),
        FixtureIn(id=121, gameweek=12, home_club_id=3, away_club_id=2),
        FixtureIn(id=131, gameweek=13, home_club_id=1, away_club_id=4),
    ]
    table = core_xp(snapshot([mid], upcoming, regular_starter(7)), ())

    fixtures_11 = [r for r in table.fixtures if r.gameweek == 11]
    assert [r.fixture_id for r in fixtures_11] == [111, 112]
    assert all(r.xp > 0 for r in fixtures_11)
    assert table.gameweek(7, 11).xp == pytest.approx(sum(r.xp for r in fixtures_11))
    assert table.gameweek(7, 11).xmins == pytest.approx(sum(r.xmins for r in fixtures_11))
    assert table.gameweek(7, 12).xp == 0
    assert table.gameweek(7, 12).xmins == 0
    assert table.gameweek(7, 13).xp > 0
    assert table.gameweeks == (11, 12, 13, 14, 15)


ONE_FIXTURE = [FixtureIn(id=111, gameweek=11, home_club_id=1, away_club_id=2)]


def test_a_footballer_ruled_out_by_fpl_news_gets_0() -> None:
    injured = FootballerIn(
        id=7, club_id=1, position="MID", status="i", chance_of_playing_next_round=0
    )
    table = core_xp(snapshot([injured], ONE_FIXTURE, regular_starter(7)), ())

    assert table.gameweek(7, 11).xp == 0
    assert table.gameweek(7, 11).xmins == 0


@pytest.mark.parametrize(
    "override",
    [
        Override(footballer_id=7, gameweek=11, start_probability=0.0),
        Override(footballer_id=7, gameweek=11, minutes_if_started=0.0),
        Override(footballer_id=7, start_probability=0.0),  # every Gameweek
    ],
)
def test_an_override_to_no_start_or_no_minutes_gives_0(override: Override) -> None:
    mid = FootballerIn(id=7, club_id=1, position="MID")
    base = snapshot([mid], ONE_FIXTURE, regular_starter(7))
    assert core_xp(base, ()).gameweek(7, 11).xp > 2

    table = core_xp(base, (override,))

    assert table.gameweek(7, 11).xp == 0
    assert table.gameweek(7, 11).xmins == 0


def test_an_override_for_another_gameweek_or_footballer_changes_nothing() -> None:
    mid = FootballerIn(id=7, club_id=1, position="MID")
    base = snapshot([mid], ONE_FIXTURE, regular_starter(7))

    table = core_xp(
        base,
        (
            Override(footballer_id=7, gameweek=12, start_probability=0.0),
            Override(footballer_id=8, start_probability=0.0),
        ),
    )

    assert table == core_xp(base, ())


def test_overrides_set_start_probability_and_minutes_if_started() -> None:
    mid = FootballerIn(id=7, club_id=1, position="MID")
    table = core_xp(
        snapshot([mid], ONE_FIXTURE, regular_starter(7)),
        (
            Override(footballer_id=7, start_probability=0.2),
            Override(footballer_id=7, gameweek=11, start_probability=0.5, minutes_if_started=60),
        ),
    )

    row = table.fixtures[0]
    assert row.start_probability == 0.5
    # 30 from starting, and a little from coming off the bench when he doesn't.
    assert 30 < row.xmins < 31


def test_start_probability_follows_recent_starts_news_and_congestion() -> None:
    every_week = [
        FixtureIn(id=100 + gw, gameweek=gw, home_club_id=1, away_club_id=2) for gw in (11, 12)
    ]
    nailed = FootballerIn(id=7, club_id=1, position="MID")
    rotated = FootballerIn(id=8, club_id=1, position="MID")
    doubtful = FootballerIn(
        id=9, club_id=1, position="MID", status="d", chance_of_playing_next_round=50
    )
    benched = [replace(row, starts=0, minutes=20) for row in regular_starter(8)[::2]]
    table = core_xp(
        snapshot(
            [nailed, rotated, doubtful],
            every_week,
            regular_starter(7) + regular_starter(8)[1::2] + benched + regular_starter(9),
        ),
        (),
    )

    def start(footballer_id: int, gameweek: int) -> float:
        return next(
            r.start_probability for r in table.fixtures_of(footballer_id) if r.gameweek == gameweek
        )

    assert start(7, 11) > 0.8
    assert start(8, 11) < start(7, 11) - 0.2
    assert start(9, 11) == pytest.approx(start(7, 11) / 2)  # 50% chance of playing
    assert start(7, 11) > start(9, 12) > start(9, 11)  # recovering

    kickoff = datetime(2026, 11, 21, 15, tzinfo=UTC)
    midweek = [
        FixtureIn(id=111, gameweek=11, home_club_id=1, away_club_id=2, kickoff=kickoff),
        FixtureIn(
            id=112, gameweek=11, home_club_id=3, away_club_id=1, kickoff=kickoff + timedelta(days=3)
        ),
    ]
    double = core_xp(snapshot([nailed], midweek, regular_starter(7)), ())
    first, second = double.fixtures_of(7)
    assert second.start_probability < first.start_probability


def test_a_finished_spell_out_of_the_side_does_not_count_against_starting() -> None:
    upcoming = [FixtureIn(id=111, gameweek=11, home_club_id=1, away_club_id=2)]
    players = [FootballerIn(id=i, club_id=1, position="FWD") for i in (7, 8, 9, 10)]
    table = core_xp(
        snapshot(
            players,
            upcoming,
            regular_starter(7)
            # Out for GW5 to GW8 (four Gameweeks), a starter before and since.
            + regular_starter(8, gameweeks=range(1, 5))
            + regular_starter(8, gameweeks=range(9, NEXT))
            # Missed GW7 and GW8 only: too short to be a spell.
            + regular_starter(9, gameweeks=range(1, 7))
            + regular_starter(9, gameweeks=range(9, NEXT))
            # Last played in GW6 and carries no news: he is not being picked.
            + regular_starter(10, gameweeks=range(1, 7)),
        ),
        (),
    )

    def start(footballer_id: int) -> float:
        return table.fixtures_of(footballer_id)[0].start_probability

    assert start(8) > start(7) - 0.1  # fewer matches of evidence: nearer the prior
    assert start(9) < start(8) - 0.1
    assert start(10) < 0.3


def test_a_regular_substitute_is_given_the_points_of_coming_on() -> None:
    upcoming = [FixtureIn(id=111, gameweek=11, home_club_id=1, away_club_id=2)]
    players = [FootballerIn(id=i, club_id=1, position="FWD") for i in (7, 8, 9)]
    off_the_bench = [replace(row, starts=0, minutes=25) for row in regular_starter(8)]
    ruled_out = replace(players[2], status="i", chance_of_playing_next_round=0)
    table = core_xp(
        snapshot(
            [players[0], players[1], ruled_out],
            upcoming,
            regular_starter(7) + off_the_bench + off_the_bench_rows(9),
        ),
        (),
    )
    substitute = table.fixtures_of(8)[0]
    assert substitute.start_probability < 0.15
    assert 15 < substitute.xmins < 25  # comes on most weeks, for about 25 minutes
    assert substitute.components is not None
    assert 0.6 < substitute.components.appearance < 1.0  # 1 point, never the 60-minute 2
    assert substitute.components.goals > 0
    assert 0 < substitute.xp < table.fixtures_of(7)[0].xp
    assert table.fixtures_of(9)[0].xp == 0  # injured: no bench either


def off_the_bench_rows(footballer_id: int) -> list[GameweekStatsIn]:
    return [replace(row, starts=0, minutes=25) for row in regular_starter(footballer_id)]


def test_coming_off_the_bench_straight_after_a_spell_out_is_easing_back() -> None:
    upcoming = [FixtureIn(id=111, gameweek=11, home_club_id=1, away_club_id=2)]
    players = [FootballerIn(id=i, club_id=1, position="FWD") for i in (8, 9)]

    def back_in_gw8(footballer_id: int) -> list[GameweekStatsIn]:
        """A starter to GW3, out GW4 to GW7, on as a substitute in GW8, starting since."""
        eased = [
            replace(row, starts=0, minutes=20) for row in regular_starter(8, gameweeks=range(8, 9))
        ]
        return (
            regular_starter(footballer_id, gameweeks=range(1, 4))
            + [replace(row, footballer_id=footballer_id) for row in eased]
            + regular_starter(footballer_id, gameweeks=range(9, NEXT))
        )

    # 9 was never out: the same GW8 off the bench is the manager's choice.
    benched_once = [
        replace(row, starts=0, minutes=20) if row.gameweek == 8 else row
        for row in regular_starter(9, gameweeks=range(4, NEXT))
    ]
    table = core_xp(snapshot(players, upcoming, back_in_gw8(8) + benched_once), ())
    assert (
        table.fixtures_of(8)[0].start_probability > table.fixtures_of(9)[0].start_probability + 0.02
    )


def scorer(footballer_id: int, gameweeks: range) -> list[GameweekStatsIn]:
    """1.0 expected goals in each of ``gameweeks``, 90 minutes each time."""
    return [
        GameweekStatsIn(
            footballer_id=footballer_id,
            gameweek=gw,
            total_points=8,
            minutes=90,
            starts=1,
            expected_goals=1.0,
        )
        for gw in gameweeks
    ]


def goal_rate_per_90(table: XpTable, footballer_id: int) -> float:
    """Goal xP back to expected goals a match (a midfielder's goal is 5 points); every
    Footballer here is set to start and play 90 minutes in an average fixture."""
    components = table.fixtures_of(footballer_id)[0].components
    assert components is not None
    return components.goals / 5


def test_few_minutes_are_pulled_toward_the_prior_and_many_barely_move() -> None:
    late = 36
    unknown, few, many = (FootballerIn(id=i, club_id=1, position="MID") for i in (7, 8, 9))
    table = core_xp(
        snapshot(
            [unknown, few, many],
            [FixtureIn(id=361, gameweek=late, home_club_id=1, away_club_id=2)],
            scorer(8, range(late - 1, late)) + scorer(9, range(1, late)),
            next_gameweek=late,
        ),
        tuple(
            Override(footballer_id=i, start_probability=1, minutes_if_started=90) for i in (7, 8, 9)
        ),
    )

    prior = goal_rate_per_90(table, 7)
    assert 0 < prior < 0.5
    assert goal_rate_per_90(table, 8) - prior < 1.0 - goal_rate_per_90(table, 8)
    assert goal_rate_per_90(table, 9) == pytest.approx(1.0, rel=0.1)


def test_the_prior_follows_last_season_and_the_club_attack() -> None:
    newcomer, last_season_star, at_strong_club = (
        FootballerIn(id=7, club_id=3, position="MID"),
        FootballerIn(id=8, club_id=3, position="MID"),
        FootballerIn(id=9, club_id=1, position="MID"),
    )
    upcoming = [
        FixtureIn(
            id=111,
            gameweek=11,
            home_club_id=1,
            away_club_id=2,
            home_expected_goals=2.4,
            away_expected_goals=0.8,
        ),
        FixtureIn(
            id=112,
            gameweek=11,
            home_club_id=3,
            away_club_id=4,
            home_expected_goals=1.2,
            away_expected_goals=1.2,
        ),
    ]
    table = core_xp(
        snapshot(
            [newcomer, last_season_star, at_strong_club],
            upcoming,
            [],
            priors={8: PriorIn(minutes=3000, starts=34, expected_goals=20.0)},
        ),
        tuple(
            Override(footballer_id=i, start_probability=1, minutes_if_started=90) for i in (7, 8, 9)
        ),
    )

    assert goal_rate_per_90(table, 8) > 2 * goal_rate_per_90(table, 7)
    assert goal_rate_per_90(table, 9) > goal_rate_per_90(table, 7)


def defensive_midfielder(footballer_id: int) -> list[GameweekStatsIn]:
    """Every finished Gameweek: 90 minutes and 14 defensive actions (CBIRT)."""
    return [replace(row, defensive_contribution=14) for row in regular_starter(footballer_id)]


def test_2024_25_rules_give_no_defensive_contribution_points_and_2025_26_rules_do() -> None:
    mid = FootballerIn(id=7, club_id=1, position="MID")
    season_2025_26 = snapshot([mid], ONE_FIXTURE, defensive_midfielder(7))
    season_2024_25 = replace(season_2025_26, season="2024-25", scoring=SCORING_2024_25)

    old = core_xp(season_2024_25, ()).fixtures[0]
    new = core_xp(season_2025_26, ()).fixtures[0]

    assert old.components is not None
    assert new.components is not None
    assert old.components.defensive_contribution == 0
    assert new.components.defensive_contribution > 0.5
    assert new.xp - old.xp == pytest.approx(new.components.defensive_contribution)


def test_rules_are_picked_by_season() -> None:
    assert scoring_rules_for("2024-25") == SCORING_2024_25
    assert scoring_rules_for("2025-26") == SCORING_2025_26
    assert scoring_rules_for("2026-27") == SCORING_2025_26


def test_identical_input_gives_identical_output() -> None:
    footballers = [
        FootballerIn(id=7, club_id=1, position="MID", status="d", chance_of_playing_next_round=75),
        FootballerIn(id=8, club_id=2, position="DEF"),
        FootballerIn(id=9, club_id=1, position="GKP"),
    ]
    stats = regular_starter(7) + regular_starter(8) + regular_starter(9)

    def run() -> XpTable:
        return core_xp(
            snapshot(footballers, ONE_FIXTURE, stats),
            (Override(footballer_id=8, gameweek=11, minutes_if_started=45),),
        )

    first, second = run(), run()
    assert first == second
    assert first.decayed == second.decayed


def full_league() -> Snapshot:
    """20 clubs of 35 Footballers (700), 10 finished Gameweeks, a double and a blank ahead."""
    clubs = range(1, 21)
    squad: tuple[tuple[Position, int], ...] = (("GKP", 2), ("DEF", 11), ("MID", 13), ("FWD", 9))
    positions: list[Position] = [position for position, count in squad for _ in range(count)]
    footballers = [
        FootballerIn(id=club * 100 + i, club_id=club, position=position, ep_next=i % 7)
        for club in clubs
        for i, position in enumerate(positions)
    ]
    kickoff = datetime(2026, 8, 15, 14, tzinfo=UTC)
    fixtures: list[FixtureIn] = []
    for gw in range(1, NEXT + 5):
        for match in range(10):
            home, away = 1 + (match + gw) % 20, 1 + (19 - match + gw) % 20
            if gw == NEXT + 2 and match < 2:
                continue  # four clubs blank
            fixtures.append(
                FixtureIn(
                    id=gw * 100 + match,
                    gameweek=gw,
                    home_club_id=home,
                    away_club_id=away,
                    kickoff=kickoff + timedelta(days=7 * gw),
                    home_expected_goals=1 + (home % 5) / 4,
                    away_expected_goals=0.8 + (away % 4) / 4,
                )
            )
    fixtures += [  # four clubs play twice in the Gameweek after next
        FixtureIn(id=9001, gameweek=NEXT + 1, home_club_id=1, away_club_id=2),
        FixtureIn(id=9002, gameweek=NEXT + 1, home_club_id=3, away_club_id=4),
    ]
    stats = [
        GameweekStatsIn(
            footballer_id=f.id,
            gameweek=gw,
            total_points=(f.id + gw) % 9,
            minutes=(0, 90, 90, 72, 25)[(f.id + gw) % 5],
            starts=(0, 1, 1, 1, 0)[(f.id + gw) % 5],
            goals_scored=0,
            assists=0,
            expected_goals=((f.id * gw) % 6) / 10,
            expected_assists=((f.id + gw) % 4) / 10,
            saves=3 if f.position == "GKP" else 0,
            bonus=(f.id + gw) % 4 // 3,
            defensive_contribution=(f.id + gw) % 15,
            yellow_cards=int((f.id + gw) % 11 == 0),
            red_cards=0,
        )
        for f in footballers
        for gw in range(1, NEXT)
    ]
    return Snapshot(
        season="2025-26",
        next_gameweek=NEXT,
        scoring=SCORING_2025_26,
        footballers=tuple(footballers),
        fixtures=tuple(fixtures),
        stats=tuple(stats),
        priors={f.id: PriorIn(minutes=2000, starts=22, expected_goals=4.0) for f in footballers},
    )


def test_a_full_run_over_700_footballers_and_5_gameweeks_is_quick() -> None:
    league = full_league()

    started = time.perf_counter()
    core = core_xp(league, ())
    baseline = baseline_xp(league, ())
    elapsed = time.perf_counter() - started

    assert len(core.by_gameweek) == len(baseline.by_gameweek) == 700 * 5
    assert elapsed < 2.5  # both models; the bar is "well under 10 s on 1 vCPU"
