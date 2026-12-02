"""Ticket 51: ``/captain`` for the Overall rank Goal, on the shared advice basis.

See ``advice_world.py`` for the clock, the clubs, team 1001's Squad and how each Footballer's xP
is chosen.
"""

import json
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta

import pytest

from fplbot.store.elite import EliteFigures, FootballerShares
from tests.advice_world import (
    GW11_SATURDAY,
    GW11_THURSDAY,
    advised_member,
    answer,
    recorded,
)
from tests.harness import BotHarness
from tests.test_rivals import your_gw10_squad

SEASON = "2026-27"

HEADER = (
    "Captain · GW11 · based on your GW10 Squad · xP model: Baseline\n"
    "FPL hides GW11 picks until the deadline (Sat 21 Nov 11:00 your time), so changes you've "
    "made since GW10 don't show yet."
)
# Strikewell (club 3) is clear; Dribbleton shares his match; Crossley is doubtful.
CLEAR = {212: 6.0, 209: 5.2, 210: 4.8, 102: 4.4}
CLEAR_ADVICE = (
    f"{HEADER}\n"
    "\n"
    "1. Strikewell (C) · 6.0 xP\n"
    "2. Dribbleton · 5.2 xP\n"
    "3. Crossley · 4.8 xP\n"
    "Evidence: Strikewell has the highest xP, 0.8 ahead of Dribbleton.\n"
    "\n"
    "Vice-captain: Fakesson · 4.4 xP\n"
    "Evidence: the highest xP among the starters /bench picks in a different match with at "
    "least an 85% chance to start (89%)."
)


# Fakesson and Strikewell are within 0.3 xP (exactly 0.3 apart); Dribbleton, 0.4 behind the top,
# is not, whatever the Elite thinks of him.
TIE = {212: 6.3, 102: 6.0, 209: 5.9}
TIE_OPTIONS = "1. Fakesson (C) · 6.0 xP\n2. Strikewell · 6.3 xP\n3. Dribbleton · 5.9 xP\n"
XP_ORDER = "1. Strikewell (C) · 6.3 xP\n2. Fakesson · 6.0 xP\n3. Dribbleton · 5.9 xP\n"
TOO_CLOSE = "Too close to call: Strikewell and Fakesson are within 0.3 xP.\n"
TOO_CLOSE_PICK_FIRST = "Too close to call: Fakesson and Strikewell are within 0.3 xP.\n"


async def elite_captains(
    bot: BotHarness, cohort: str, shares: Mapping[int, float], gameweek: int = 10
) -> None:
    """Elite figures as the sampler stores them, with these captain shares."""
    figures = EliteFigures(
        cohort=cohort,
        gameweek=gameweek,
        cohort_size=10_000,
        target_size=100,
        sample_size=100,
        margin_of_error=0.1,
        footballers={
            f: FootballerShares(share, share, share, share) for f, share in shares.items()
        },
        chips={},
    )
    await bot.app.elite_store.save(SEASON, figures, bot.clock.now())


def advice_after_header(reply: str) -> str:
    return reply.split("\n\n", 1)[1]


# What a Mini-league Goal adds with no Rival captains known (ticket 52): the options and the
# vice-captain are the same.
NO_RIVAL_CAPTAINS = (
    "Goal risk: it's close in Office League (19 pts behind Priya's Picks, 7 pts ahead of Tomo "
    "Town, 2 Gameweeks left), but I don't have your Rivals' GW10 captains, so xP decides.\n"
)


@pytest.mark.parametrize(
    ("league", "goal_risk"), [(None, ""), ("Office League", NO_RIVAL_CAPTAINS)]
)
async def test_a_clear_captain_shows_the_top_3_with_xp_and_evidence(
    bot: BotHarness, league: str | None, goal_risk: str
) -> None:
    alice = await advised_member(bot, CLEAR, doubtful=[210], league=league)

    await alice.send("/captain")

    before_vice, vice = CLEAR_ADVICE.split("\n\nVice")
    assert alice.last_reply == f"{before_vice}\n{goal_risk}\nVice{vice}"


async def test_a_tie_is_broken_by_the_elite_captain_share_for_the_members_rank(
    bot: BotHarness,
) -> None:
    alice = await advised_member(bot, TIE)
    # Alice is ranked 84,213th: in the top 100k, so the top 10k is her cohort.
    await elite_captains(bot, "10k", {102: 0.55, 212: 0.3, 209: 0.9})
    await elite_captains(bot, "100k", {102: 0.1, 212: 0.8})

    await alice.send("/captain")

    assert advice_after_header(alice.last_reply) == (
        f"{TIE_OPTIONS}{TOO_CLOSE_PICK_FIRST}"
        "Practice: tie broken by Elite captain share (top 10k, GW10): Fakesson 55%, "
        "Strikewell 30%.\n"
        "\n"
        "Vice-captain: Strikewell · 6.3 xP\n"
        "Evidence: the highest xP among the starters /bench picks in a different match with at "
        "least an 85% chance to start (89%)."
    )


async def test_a_member_ranked_outside_the_top_100k_is_compared_with_the_top_100k(
    bot: BotHarness,
) -> None:
    history = recorded("entry/1001/history")
    history["current"][-1]["overall_rank"] = 150_000
    bot.fpl.respond("entry/1001/history/", answer(history))
    alice = await advised_member(bot, TIE)
    await elite_captains(bot, "10k", {102: 0.1, 212: 0.8})
    await elite_captains(bot, "100k", {102: 0.4, 212: 0.2})

    await alice.send("/captain")

    assert (
        "Practice: tie broken by Elite captain share (top 100k, GW10): Fakesson 40%, "
        "Strikewell 20%." in alice.last_reply
    )


@pytest.mark.parametrize(
    ("figures_for", "reason"),
    [
        (None, "no Elite captain shares (top 10k) for GW10"),
        (9, "Elite captain shares (top 10k) are stale, from GW9"),
    ],
)
async def test_without_current_elite_figures_the_higher_xp_wins_and_says_so(
    bot: BotHarness, figures_for: int | None, reason: str
) -> None:
    alice = await advised_member(bot, TIE)
    if figures_for is not None:
        await elite_captains(bot, "10k", {102: 0.9}, gameweek=figures_for)

    await alice.send("/captain")

    assert advice_after_header(alice.last_reply).startswith(
        f"{XP_ORDER}{TOO_CLOSE}Evidence: tie broken by xP, the higher wins: {reason}.\n"
    )


async def test_level_elite_shares_leave_the_tie_to_xp(bot: BotHarness) -> None:
    alice = await advised_member(bot, TIE)
    await elite_captains(bot, "10k", {209: 0.9})  # nobody sampled captains either of the two

    await alice.send("/captain")

    assert advice_after_header(alice.last_reply).startswith(
        f"{XP_ORDER}{TOO_CLOSE}Evidence: Elite captain shares (top 10k, GW10) don't separate "
        "them (Strikewell 0%, Fakesson 0%), so the higher xP wins.\n"
    )


async def test_a_double_gameweek_captain_gets_a_vice_from_neither_of_his_matches(
    bot: BotHarness,
) -> None:
    # Strikewell's club 3 plays clubs 2 (Saturday) and 1 (Thursday); Passmore moves to club 5.
    # His xP is the two matches summed. Fakesson and Placeholder each meet him once.
    alice = await advised_member(
        bot,
        {212: 9.0, 102: 6.0, 103: 5.0, 208: 4.0},
        matches=((2, 3, GW11_SATURDAY), (3, 1, GW11_THURSDAY), (5, 6, GW11_SATURDAY)),
        clubs={208: 5},
    )

    await alice.send("/captain")

    assert advice_after_header(alice.last_reply) == (
        "1. Strikewell (C) · 9.0 xP\n"
        "2. Fakesson · 6.0 xP\n"
        "3. Placeholder · 5.0 xP\n"
        "Evidence: Strikewell has the highest xP, 3.0 ahead of Fakesson.\n"
        "\n"
        "Vice-captain: Passmore · 4.0 xP\n"
        "Evidence: the highest xP among the starters /bench picks in a different match with at "
        "least an 85% chance to start (89%)."
    )


async def test_blanks_score_nothing_and_there_may_be_no_vice_captain(bot: BotHarness) -> None:
    # Only clubs 2 and 3 play: Fakesson's club blanks, and every other starter who plays is in
    # the captain's match. Benchwood and Sparesby on the bench cannot be vice either.
    alice = await advised_member(bot, {212: 6.0, 102: 9.0}, matches=((2, 3, GW11_SATURDAY),))

    await alice.send("/captain")

    reply = advice_after_header(alice.last_reply)
    assert reply.startswith("1. Strikewell (C) · 6.0 xP\n2. ")
    assert "2. Fakesson · 0.0 xP" in reply  # 9.0 had he played
    assert reply.endswith(
        "\n\nVice-captain: none of the starters /bench picks in a different match has at "
        "least an 85% chance to start."
    )


async def test_the_vice_captain_comes_from_the_xi_bench_recommends(bot: BotHarness) -> None:
    # Lastpick (club 1, a different match from Strikewell) sat on the GW10 bench; /bench brings
    # him in, so he may be vice-captain.
    alice = await advised_member(bot, {212: 6.0, 213: 5.0, 102: 4.4})

    await alice.send("/captain")
    captain = alice.last_reply
    await alice.send("/bench")

    assert "\nVice-captain: Lastpick · 5.0 xP\n" in captain
    assert "Lastpick 5.0" in alice.last_reply.split("Bench, in order:")[0]


async def test_a_footballer_bench_would_bench_is_not_vice_captain(bot: BotHarness) -> None:
    # Backline (club 1) was in the GW10 XI and is the only starter outside Strikewell's match
    # with any xP, but ten of the others have more: /bench benches him.
    xp = {212: 6.0, 103: 4.0, 213: 4.0, 203: 2.0}
    xp |= dict.fromkeys((204, 205, 206, 207, 208, 209, 211), 4.0)
    alice = await advised_member(bot, xp, clubs={207: 2, 213: 2})

    await alice.send("/captain")
    captain = alice.last_reply
    await alice.send("/bench")

    assert "Backline" in alice.last_reply.split("Bench, in order:")[1]
    assert captain.endswith(
        "\nVice-captain: none of the starters /bench picks in a different match has at least "
        "an 85% chance to start."
    )


@pytest.mark.parametrize("named_by", ["picks", "history"])
async def test_after_a_free_hit_the_advice_uses_the_squad_the_team_goes_back_to(
    bot: BotHarness, named_by: str
) -> None:
    # The GW10 Free Hit Squad swaps Strikewell for Testkeeper, who has the most xP of all.
    free_hit = json.loads(your_gw10_squad().body)
    for pick in free_hit["picks"]:
        if pick["element"] == 212:
            pick["element"] = 101
    history = recorded("entry/1001/history")
    if named_by == "picks":  # all FPL says until the Gameweek is final
        free_hit["active_chip"] = "freehit"
    else:  # picks stored without their Chip: history names it
        history["chips"].append({"name": "freehit", "event": 10})
    bot.fpl.respond("entry/1001/history/", answer(history))
    bot.fpl.respond("entry/1001/event/10/picks/", answer(free_hit))
    bot.fpl.respond("entry/1001/event/9/picks/", your_gw10_squad(gameweek=9))
    alice = await advised_member(bot, {101: 8.0, 212: 6.0})

    await alice.send("/captain")

    assert alice.last_reply.startswith(
        "Captain · GW11 · based on your GW9 Squad · xP model: Baseline\n"
        "You played a Free Hit in GW10, so this uses the GW9 Squad your team goes back to.\n"
        "FPL hides GW11 picks until the deadline (Sat 21 Nov 11:00 your time), so changes you've "
        "made since GW10 don't show yet.\n"
        "\n"
        "1. Strikewell (C) · 6.0 xP\n"
    )
    assert "Testkeeper" not in alice.last_reply


async def test_the_header_names_the_model_in_use(bot: BotHarness) -> None:
    alice = await advised_member(bot, CLEAR)
    bot.model_in_use = "core"
    await bot.restart()

    await alice.send("/captain")

    assert alice.last_reply.startswith(
        "Captain · GW11 · based on your GW10 Squad · xP model: Core\n"
    )


async def test_captain_advice_is_only_sent_when_asked(bot: BotHarness) -> None:
    alice = await advised_member(bot, CLEAR)
    before = list(alice.replies)

    # Through the scheduled morning and deadline -90 xP runs, the deadline and its picks.
    await bot.start_scheduling(price_history=False, xp=True)
    await bot.advance(datetime(2026, 11, 21, 12, 0, tzinfo=UTC) - bot.clock.now())

    assert alice.replies == before


async def test_with_nothing_to_advise_on_captain_says_what_is_missing(bot: BotHarness) -> None:
    alice = await bot.active_member(user_id=2001, team_id=1001)
    bob = await bot.active_member(user_id=2002, team_id=1002)  # FPL hides his Squad
    await bot.advance(timedelta(minutes=1))

    await alice.send("/captain")
    await bob.send("/captain")

    assert alice.last_reply == "I don't have Expected points for GW11 yet. Try again later."
    assert bob.last_reply == (
        "I don't have your Squad from the GW10 deadline yet, so there's nothing to advise on. "
        "Try again later."
    )
