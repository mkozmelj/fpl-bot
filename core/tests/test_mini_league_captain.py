"""Ticket 52: ``/captain`` for the Mini-league Goal, and the Rival history behind it.

See ``advice_world.py`` for the clock, the clubs and team 1001's Squad. The recorded season ends
at GW12, so from GW11 there are 2 Gameweeks left, and with no Rival history sigma is the prior of
15: a lead of L points is z = L / 21.2.

Team 1001 (Alex's Aces) is in the Office League; its standings, its Rivals' GW10 Squads and the
weekly points are scripted per test.
"""

from collections.abc import Mapping
from datetime import datetime

import pytest

from fplbot.sources.fpl import FplResponse
from tests.advice_world import advised_member, answer
from tests.harness import BotHarness, Chat, fpl_fixture
from tests.test_league import (
    Row,
    advance_to,
    bootstrap_with_gw11_final,
    h2h_match,
    member_with_goal,
    standings,
)
from tests.test_rivals import picks
from tests.test_season_rollover import rows

# Fakesson and Strikewell are within 0.3 xP; Dribbleton is not.
TIE = {212: 6.3, 102: 6.0, 209: 5.9}
EVERYONE = (101, 102, 103, 201, 202, 203, 204, 205, 206, 207, 208, 209, 210, 211, 212, 213)
VICE_REASON = (
    "Evidence: the highest xP among the starters /bench picks in a different match with at "
    "least an 85% chance to start (89%)."
)


def rival_squad(captain: int, *, without: int = 211) -> FplResponse:
    """A Rival's GW10 Squad: every Footballer of the world but ``without``."""
    squad = [captain, *(f for f in EVERYONE if f not in (captain, without))]
    return picks(squad[:11], squad[11:], captain=captain)


async def member_in_league(
    bot: BotHarness,
    table: list[Row],
    xp: Mapping[int, float],
    squads: Mapping[int, FplResponse],
    *,
    league: str | None = "Office League",
    last_gameweek: int | None = None,
) -> Chat:
    bot.fpl.respond("leagues-classic/501/standings/", standings("Office League", table))
    for entry, squad in squads.items():
        bot.fpl.respond(f"entry/{entry}/event/10/picks/", squad)
    return await advised_member(bot, xp, league=league, last_gameweek=last_gameweek)


def advice_after_header(reply: str) -> str:
    return reply.split("\n\n", 1)[1]


LEADING: list[Row] = [
    (1, 1, 560, 1001, "Alex's Aces"),
    (2, 2, 520, 3001, "Dave's Dynamos"),
    (3, 3, 500, 3002, "Priya's Picks"),
]


async def test_ahead_matches_the_rivals_most_common_captain_within_the_tie_band(
    bot: BotHarness,
) -> None:
    alice = await member_in_league(
        bot, LEADING, TIE, {3001: rival_squad(102), 3002: rival_squad(102)}
    )

    await alice.send("/captain")

    assert advice_after_header(alice.last_reply) == (
        "1. Fakesson (C) · 6.0 xP\n"
        "2. Strikewell · 6.3 xP\n"
        "3. Dribbleton · 5.9 xP\n"
        "Too close to call: Fakesson and Strikewell are within 0.3 xP.\n"
        "Practice: tie broken by Rival captain share (2 Rivals, GW10): Fakesson 100%, "
        "Strikewell 0%.\n"
        "Goal risk: you're ahead in Office League (40 pts ahead of Dave's Dynamos, 2 Gameweeks "
        "left), so I match your Rivals' most common captain, Fakesson.\n"
        "\n"
        "Vice-captain: Strikewell · 6.3 xP\n"
        f"{VICE_REASON}"
    )


async def test_ahead_does_not_give_up_xp_to_match_a_captain_outside_the_tie_band(
    bot: BotHarness,
) -> None:
    alice = await member_in_league(
        bot, LEADING, {212: 6.0, 209: 5.0}, {3001: rival_squad(209), 3002: rival_squad(209)}
    )

    await alice.send("/captain")

    reply = advice_after_header(alice.last_reply)
    assert reply.startswith("1. Strikewell (C) · 6.0 xP\n2. Dribbleton · 5.0 xP\n")
    assert (
        "Evidence: Strikewell has the highest xP, 1.0 ahead of Dribbleton.\n"
        "Goal risk: you're ahead in Office League (40 pts ahead of Dave's Dynamos, 2 Gameweeks "
        "left), but your Rivals' most common captain, Dribbleton, isn't within 0.3 xP of your "
        "best option, so I don't give up xP to match them.\n" in reply
    )


# Alex is 19 pts behind Priya (z = -0.9) and 7 ahead of Tomo (z = 0.3).
MID_TABLE: list[Row] = [
    (1, 1, 540, 3001, "Dave's Dynamos"),
    (2, 3, 531, 3002, "Priya's Picks"),
    (3, 5, 512, 1001, "Alex's Aces"),
    (4, 2, 505, 3004, "Tomo Town"),
    (5, 4, 478, 1002, "Bojan United"),
    (6, 6, 466, 3006, "Marko's Men"),
]


async def test_close_uses_the_rival_captain_share_in_place_of_the_elite(bot: BotHarness) -> None:
    # The nearest 2 above and below: 3 of the 4 captain Fakesson. Marko's Men is further off.
    alice = await member_in_league(
        bot,
        MID_TABLE,
        TIE,
        {
            3001: rival_squad(102),
            3002: rival_squad(102),
            3004: rival_squad(102),
            1002: rival_squad(212),
            3006: rival_squad(212),
        },
    )

    await alice.send("/captain")

    assert advice_after_header(alice.last_reply) == (
        "1. Fakesson (C) · 6.0 xP\n"
        "2. Strikewell · 6.3 xP\n"
        "3. Dribbleton · 5.9 xP\n"
        "Too close to call: Fakesson and Strikewell are within 0.3 xP.\n"
        "Practice: tie broken by Rival captain share (4 Rivals, GW10): Fakesson 75%, "
        "Strikewell 25%.\n"
        "Goal risk: it's close in Office League (19 pts behind Priya's Picks, 7 pts ahead of "
        "Tomo Town, 2 Gameweeks left), so the usual rules apply, with your Rivals' captains in "
        "place of the Elite's.\n"
        "\n"
        "Vice-captain: Strikewell · 6.3 xP\n"
        f"{VICE_REASON}"
    )


# Alex is 30 pts behind Priya (z = -1.4) and 72 ahead of Tomo (z = 3.4): behind is the nearer.
BEHIND: list[Row] = [
    (1, 1, 542, 3002, "Priya's Picks"),
    (2, 2, 512, 1001, "Alex's Aces"),
    (3, 3, 440, 3004, "Tomo Town"),
]


async def test_behind_offers_a_captain_the_leading_rival_lacks_as_a_variance_choice(
    bot: BotHarness,
) -> None:
    # Fakesson is within 10% of Strikewell's 6.0, and Priya doesn't have him.
    alice = await member_in_league(
        bot,
        BEHIND,
        {212: 6.0, 209: 5.8, 102: 5.5, 103: 4.0},
        {3002: rival_squad(212, without=102), 3004: rival_squad(212)},
    )

    await alice.send("/captain")

    assert advice_after_header(alice.last_reply) == (
        "1. Fakesson (C) · 5.5 xP\n"
        "2. Strikewell · 6.0 xP\n"
        "3. Dribbleton · 5.8 xP\n"
        "Evidence: Fakesson has 5.5 xP; Strikewell has the highest, 6.0.\n"
        "Goal risk: you're behind in Office League (30 pts behind Priya's Picks, 72 pts ahead "
        "of Tomo Town, 2 Gameweeks left). Fakesson is a variance choice: Priya's Picks doesn't "
        "have him and he is within 10% of the highest xP. It is a way to catch up that gives up "
        "some expected points.\n"
        "\n"
        "Vice-captain: Strikewell · 6.0 xP\n"
        f"{VICE_REASON}"
    )
    assert "better" not in alice.last_reply


async def test_behind_without_a_differential_keeps_the_top_xp_pick(bot: BotHarness) -> None:
    # Priya lacks only Fakesson, more than 10% below. The tie at the top goes to xP, whatever
    # the Rivals captain.
    alice = await member_in_league(
        bot,
        BEHIND,
        {212: 6.0, 209: 5.8, 102: 5.3},
        {3002: rival_squad(209, without=102), 3004: rival_squad(209)},
    )

    await alice.send("/captain")

    assert advice_after_header(alice.last_reply).startswith(
        "1. Strikewell (C) · 6.0 xP\n"
        "2. Dribbleton · 5.8 xP\n"
        "3. Fakesson · 5.3 xP\n"
        "Too close to call: Strikewell and Dribbleton are within 0.3 xP.\n"
        "Evidence: tie broken by xP, the higher wins.\n"
        "Goal risk: you're behind in Office League (30 pts behind Priya's Picks, 72 pts ahead "
        "of Tomo Town, 2 Gameweeks left). No captain Priya's Picks lacks is within 10% of the "
        "highest xP, so the top-xP pick stands.\n"
    )
    assert "variance" not in alice.last_reply


async def test_hopeless_says_so_and_suggests_switching_the_goal(bot: BotHarness) -> None:
    # 48 pts behind with 2 Gameweeks left: z = -2.3.
    table: list[Row] = [
        (1, 1, 560, 3002, "Priya's Picks"),
        (2, 2, 512, 1001, "Alex's Aces"),
    ]
    alice = await member_in_league(
        bot, table, {212: 6.0, 102: 5.8}, {3002: rival_squad(212, without=102)}
    )

    await alice.send("/captain")

    assert advice_after_header(alice.last_reply) == (
        "1. Strikewell (C) · 6.0 xP\n"
        "2. Fakesson · 5.8 xP\n"
        "3. Placeholder · 0.0 xP\n"
        "Too close to call: Strikewell and Fakesson are within 0.3 xP.\n"
        "Evidence: tie broken by xP, the higher wins.\n"
        "Goal risk: honestly, you're too far behind to catch up in Office League (48 pts behind "
        "Priya's Picks, 2 Gameweeks left). The top-xP pick stands. Consider switching your Goal "
        "to Overall rank with /goal.\n"
        "\n"
        "Vice-captain: Fakesson · 5.8 xP\n"
        f"{VICE_REASON}"
    )


async def test_behind_with_more_than_6_gameweeks_left_is_too_early_for_a_variance_choice(
    bot: BotHarness,
) -> None:
    # A season to GW20 leaves 10: 60 pts behind is z = -1.3.
    table: list[Row] = [
        (1, 1, 572, 3002, "Priya's Picks"),
        (2, 2, 512, 1001, "Alex's Aces"),
    ]
    alice = await member_in_league(
        bot,
        table,
        {212: 6.0, 102: 5.8},
        {3002: rival_squad(212, without=102)},
        last_gameweek=20,
    )

    await alice.send("/captain")

    assert (
        "Goal risk: you're behind in Office League (60 pts behind Priya's Picks, 10 Gameweeks "
        "left). With more than 6 Gameweeks left it's early for a variance choice, so the "
        "top-xP pick stands.\n" in alice.last_reply
    )
    assert alice.last_reply.split("\n\n")[1].startswith("1. Strikewell (C)")


def history(points: Mapping[int, int], *, hit: int = 0) -> FplResponse:
    """A synthetic ``entry/{id}/history/``: FPL's points per Gameweek and each one's transfer
    cost."""
    rows = [
        {
            "event": gameweek,
            "points": scored,
            "total_points": 500,
            "rank": 1,
            "overall_rank": 84_213,
            "bank": 0,
            "value": 1000,
            "event_transfers": 0,
            "event_transfers_cost": hit,
            "points_on_bench": 0,
        }
        for gameweek, scored in points.items()
    ]
    return answer({"current": rows, "past": [], "chips": []})


# Weekly points differences against the Rival below, for the last ``len`` Gameweeks to GW10.
SWINGS = (40, -40, 40, -40, 40, -40, 40, -40)


@pytest.mark.parametrize(
    ("differences", "lead", "opening"),
    [
        # No history: the prior of 15 alone (z = 1.2).
        ((), 25, "you're ahead"),
        # 8 Gameweeks of big swings widen sigma (z = 0.4).
        (SWINGS, 25, "it's close"),
        # Identical weeks, but only 3 of them: sigma stays near the prior (z = 0.6).
        ((5,) * 3, 10, "it's close"),
        # 8 identical weeks: the empirical sigma, almost nil, takes over.
        ((5,) * 8, 10, "you're ahead"),
    ],
)
async def test_sigma_leans_on_the_prior_until_there_are_8_gameweeks_of_history(
    bot: BotHarness, differences: tuple[int, ...], lead: int, opening: str
) -> None:
    gameweeks = range(11 - len(differences), 11)
    if differences:
        yours = dict.fromkeys(gameweeks, 50)
        # A 4-point hit on every Rival week: the difference is of points net of hits.
        theirs = {g: 54 - d for g, d in zip(gameweeks, differences, strict=True)}
        bot.fpl.respond("entry/1001/history/", history(yours))
        bot.fpl.respond("entry/3001/history/", history(theirs, hit=4))
    table: list[Row] = [
        (1, 1, 512, 1001, "Alex's Aces"),
        (2, 2, 512 - lead, 3001, "Dave's Dynamos"),
    ]
    alice = await member_in_league(bot, table, TIE, {3001: rival_squad(102)})

    await alice.send("/captain")

    assert f"Goal risk: {opening} in Office League ({lead} pts ahead" in alice.last_reply


def history_requests(bot: BotHarness) -> list[str]:
    return sorted(
        path
        for path in bot.fpl.requested_paths
        if path.startswith("entry/3") and path.endswith("/history")
    )


async def test_rival_history_is_only_for_mini_league_members_and_goes_with_the_league(
    bot: BotHarness,
) -> None:
    for entry in (3001, 3002, 3004):
        bot.fpl.respond(f"entry/{entry}/history/", history({9: 60, 10: 55, 11: 20}))
    await member_with_goal(bot, user_id=2002, team_id=1002)  # Overall rank, same league
    assert history_requests(bot) == []

    alice = await member_with_goal(bot, user_id=2001, team_id=1001, league="Office League")

    # Alex is 3rd: only Priya's Picks above and Tomo Town below. GW11 isn't final.
    assert history_requests(bot) == ["entry/3002/history", "entry/3004/history"]
    stored = rows(await bot.database_text(), "rival_gameweeks")
    assert "rival_gameweeks: ('2026-27', 3002, 10, 55)" in stored
    assert len(stored) == 4

    # After GW11 is final the gw-final job reads it too.
    bot.fpl.respond("bootstrap-static/", bootstrap_with_gw11_final())
    bot.fpl.respond("event/11/live/", fpl_fixture("event/10/live/"))
    await advance_to(bot, datetime.fromisoformat("2026-11-22T12:00:00Z"))
    assert await bot.run_job("gw-final", bot.app.gameweek_final.job(refresh=True))

    assert "rival_gameweeks: ('2026-27', 3002, 11, 20)" in await bot.database_text()

    # Bob (Overall rank) still follows the league: its Rivals' data stays.
    await alice.send("/leave")
    await alice.press("Delete my data")
    assert rows(await bot.database_text(), "rival_gameweeks")

    bob = bot.private_chat(2002)
    await bob.send("/leave")
    await bob.press("Delete my data")
    assert not rows(await bot.database_text(), "rival_gameweeks")


async def test_a_head_to_head_goal_league_uses_the_opponents_captain(bot: BotHarness) -> None:
    bot.fpl.respond(
        "leagues-h2h-matches/league/601/?event=11&entry=1001&page=1",
        h2h_match((3201, "Knockout Kings"), (1001, "Alex's Aces")),
    )
    bot.fpl.respond("entry/3201/event/10/picks/", rival_squad(102))
    alice = await advised_member(bot, TIE, league="Cup Rivals H2H")

    await alice.send("/captain")

    assert advice_after_header(alice.last_reply).startswith(
        "1. Fakesson (C) · 6.0 xP\n"
        "2. Strikewell · 6.3 xP\n"
        "3. Dribbleton · 5.9 xP\n"
        "Too close to call: Fakesson and Strikewell are within 0.3 xP.\n"
        "Practice: tie broken by Rival captain share (1 Rival, GW10): Fakesson 100%, "
        "Strikewell 0%.\n"
        "Goal risk: Cup Rivals H2H is head-to-head, so I don't measure a points lead; your "
        "GW11 opponent's GW10 captain takes the Elite's place.\n"
    )


async def test_without_the_goal_leagues_table_captain_gives_the_overall_rank_advice(
    bot: BotHarness,
) -> None:
    bot.fpl.respond("leagues-classic/501/standings/", FplResponse(404, b"{}", {}))
    alice = await advised_member(bot, TIE, league="Office League")

    await alice.send("/captain")

    assert advice_after_header(alice.last_reply).startswith(
        "1. Strikewell (C) · 6.3 xP\n"
        "2. Fakesson · 6.0 xP\n"
        "3. Dribbleton · 5.9 xP\n"
        "Too close to call: Strikewell and Fakesson are within 0.3 xP.\n"
        "Evidence: tie broken by xP, the higher wins: no Elite captain shares (top 10k) for "
        "GW10.\n"
        "Goal risk: I can't see your place in Office League yet, so this is the Overall rank "
        "advice.\n"
    )
