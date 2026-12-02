"""Team strength (ticket 46): the pure function in ``prediction`` that rates clubs from played
matches and gives every fixture its expected goals.

Like the xP model, this is the approved pure-function seam: the backtest needs the same
function, and its correctness isn't visible through Telegram.
"""

from datetime import UTC, datetime, timedelta

from fplbot.prediction.team_ratings import (
    MatchEvidence,
    ScheduledFixture,
    TeamStrength,
    team_strength,
)

AS_OF = datetime(2026, 12, 1, 6, 0, tzinfo=UTC)
STRONG, MIDDLE, WEAK = 1, 2, 3
CLUBS = (STRONG, MIDDLE, WEAK)


def played(
    home: int,
    away: int,
    goals: tuple[int, int] | None,
    *,
    days_ago: int = 30,
    odds: tuple[float, float, float] | None = None,
    over_under: tuple[float, float] | None = None,
    match_xg: tuple[float, float] | None = None,
    fpl_xg: tuple[float, float] | None = None,
) -> MatchEvidence:
    return MatchEvidence(
        home_club_id=home,
        away_club_id=away,
        played_at=AS_OF - timedelta(days=days_ago),
        goals=goals,
        closing_odds=odds,
        closing_over_under=over_under,
        match_xg=match_xg,
        fpl_xg=fpl_xg,
    )


# A season so far in which club 1 beats everyone, club 3 loses to everyone, with odds and xG
# that agree.
FULL_EVIDENCE = (
    played(
        STRONG,
        MIDDLE,
        (3, 1),
        days_ago=90,
        odds=(1.6, 4.0, 5.5),
        over_under=(1.7, 2.2),
        match_xg=(2.4, 0.9),
        fpl_xg=(2.2, 1.0),
    ),
    played(
        MIDDLE,
        WEAK,
        (2, 0),
        days_ago=80,
        odds=(1.8, 3.6, 4.5),
        over_under=(2.0, 1.9),
        match_xg=(1.9, 0.7),
        fpl_xg=(1.8, 0.8),
    ),
    played(
        WEAK,
        STRONG,
        (0, 3),
        days_ago=70,
        odds=(6.5, 4.6, 1.5),
        over_under=(1.8, 2.1),
        match_xg=(0.6, 2.5),
        fpl_xg=(0.7, 2.3),
    ),
    played(
        MIDDLE,
        STRONG,
        (1, 2),
        days_ago=60,
        odds=(3.9, 3.7, 1.9),
        over_under=(1.9, 2.0),
        match_xg=(1.1, 1.8),
        fpl_xg=(1.2, 1.7),
    ),
    played(
        WEAK,
        MIDDLE,
        (1, 1),
        days_ago=50,
        odds=(3.6, 3.4, 2.1),
        over_under=(2.1, 1.8),
        match_xg=(0.9, 1.4),
        fpl_xg=(1.0, 1.3),
    ),
    played(
        STRONG,
        WEAK,
        (4, 0),
        days_ago=40,
        odds=(1.3, 5.5, 9.0),
        over_under=(1.5, 2.6),
        match_xg=(3.0, 0.4),
        fpl_xg=(2.8, 0.5),
    ),
)
UPCOMING = (
    ScheduledFixture(fixture_id=201, home_club_id=STRONG, away_club_id=WEAK),
    ScheduledFixture(fixture_id=202, home_club_id=WEAK, away_club_id=STRONG),
    ScheduledFixture(fixture_id=203, home_club_id=MIDDLE, away_club_id=WEAK),
)


def goals_in(strength: TeamStrength, fixture_id: int) -> tuple[float, float]:
    rated = strength.fixture(fixture_id)
    return rated.home_expected_goals, rated.away_expected_goals


def test_a_stronger_club_gets_more_expected_goals() -> None:
    strength = team_strength(CLUBS, FULL_EVIDENCE, UPCOMING, AS_OF)

    strong_home, weak_away = goals_in(strength, 201)
    weak_home, strong_away = goals_in(strength, 202)
    middle_home, weak_away_to_middle = goals_in(strength, 203)
    assert strong_home > weak_away
    assert strong_away > weak_home
    assert strong_home > middle_home
    assert weak_away_to_middle > weak_away  # the Middle club concedes more than the Strong one
    assert strength.attack[STRONG] > strength.attack[MIDDLE] > strength.attack[WEAK]
    assert strength.defence[STRONG] > strength.defence[WEAK]


def test_ratings_are_deterministic_for_a_fixed_input() -> None:
    first = team_strength(CLUBS, FULL_EVIDENCE, UPCOMING, AS_OF)
    again = team_strength(CLUBS, tuple(reversed(FULL_EVIDENCE)), UPCOMING, AS_OF)

    assert first == again


def test_the_home_club_is_favoured_between_equal_clubs() -> None:
    # Equal clubs (each wins at home, by the same score), so only home advantage separates them.
    evidence = (
        played(STRONG, WEAK, (2, 1), days_ago=60),
        played(WEAK, STRONG, (2, 1), days_ago=50),
        played(STRONG, MIDDLE, (2, 1), days_ago=40),
        played(MIDDLE, STRONG, (2, 1), days_ago=30),
        played(MIDDLE, WEAK, (2, 1), days_ago=20),
        played(WEAK, MIDDLE, (2, 1), days_ago=10),
    )

    strength = team_strength(CLUBS, evidence, UPCOMING, AS_OF)

    home, away = goals_in(strength, 201)
    assert strength.home_advantage > 0
    assert home > away


def test_results_alone_still_rate_clubs_when_odds_and_xg_are_missing() -> None:
    results_only = tuple(
        played(m.home_club_id, m.away_club_id, m.goals, days_ago=(AS_OF - m.played_at).days)
        for m in FULL_EVIDENCE
    )

    strength = team_strength(CLUBS, results_only, UPCOMING, AS_OF)

    strong_home, weak_away = goals_in(strength, 201)
    assert strong_home > weak_away
    assert strength.attack[STRONG] > strength.attack[WEAK]


def test_odds_alone_rate_a_match_without_a_known_score() -> None:
    # Only the bookmakers' closing prices are known: they still say who is stronger.
    evidence = (
        played(STRONG, WEAK, None, odds=(1.3, 5.5, 9.0)),
        played(WEAK, STRONG, None, odds=(6.5, 4.6, 1.5)),
    )

    strength = team_strength(CLUBS, evidence, UPCOMING, AS_OF)

    strong_home, weak_away = goals_in(strength, 201)
    assert strong_home > weak_away


def test_matches_after_the_rating_moment_are_ignored() -> None:
    later = played(WEAK, STRONG, (5, 0), days_ago=-3)

    with_later = team_strength(CLUBS, (*FULL_EVIDENCE, later), UPCOMING, AS_OF)

    assert with_later == team_strength(CLUBS, FULL_EVIDENCE, UPCOMING, AS_OF)


def test_with_no_evidence_every_fixture_gets_the_same_league_average_goals() -> None:
    strength = team_strength(CLUBS, (), UPCOMING, AS_OF)

    rated = {goals_in(strength, fixture.fixture_id) for fixture in UPCOMING}
    assert len(rated) == 1
    ((home, away),) = rated
    assert 1.0 < away < home < 2.0
