"""Ticket 53: ``/bench``, the starting XI, bench order and P(needed), through the delivery seam.

See ``advice_world.py`` for the clock, the clubs, team 1001's Squad and how each Footballer's xP
is chosen. Rules that take many Squads are checked in ``test_bench_logic.py``.
"""

import json

from tests.advice_world import advised_member, answer
from tests.harness import BotHarness
from tests.test_rivals import your_gw10_squad

HEADER = (
    "Bench · GW11 · based on your GW10 Squad · xP model: Baseline\n"
    "FPL hides GW11 picks until the deadline (Sat 21 Nov 11:00 your time), so changes you've "
    "made since GW10 don't show yet."
)
# The best XI is 3-5-2: Reservo (on the bench in GW10) plays and Tackleton sits.
XP = {
    201: 4.0,
    202: 1.0,
    203: 5.0,
    204: 4.8,
    205: 4.6,
    206: 3.0,
    207: 2.0,
    102: 6.0,
    208: 5.8,
    209: 5.6,
    210: 5.4,
    211: 5.2,
    212: 6.2,
    103: 4.4,
    213: 2.8,
}
XI = (
    "XI (3-5-2) · 57.0 xP\n"
    "GKP: Gatekeep 4.0\n"
    "DEF: Backline 5.0, Wallace 4.8, Blockley 4.6\n"
    "MID: Fakesson 6.0, Passmore 5.8, Dribbleton 5.6, Crossley 5.4, Reservo 5.2\n"
    "FWD: Strikewell 6.2, Placeholder 4.4\n"
    "Evidence: no legal formation of your Squad has more xP."
)
ORDER_REASON = (
    "Evidence: outfield subs are ordered by P(needed) times xP if he plays. P(needed) comes from "
    "chances to start and legal formations."
)


async def test_bench_shows_the_best_xi_and_the_bench_order_with_p_needed(
    bot: BotHarness,
) -> None:
    alice = await advised_member(bot, XP)

    await alice.send("/bench")

    # Everyone starts with 0.885. Tackleton (a defender) can replace any of the ten outfield
    # starters: 1 - 0.885^10 = 70%.
    assert alice.last_reply == (
        f"{HEADER}\n"
        "\n"
        f"{XI}\n"
        "\n"
        "Bench, in order:\n"
        "Sub GKP: Benchwood · 1.1 xP if he plays · P(needed) 11%\n"
        "1. Tackleton · 3.4 xP if he plays · P(needed) 70%\n"
        "2. Lastpick · 3.2 xP if he plays · P(needed) 34%\n"
        "3. Sparesby · 2.3 xP if he plays · P(needed) 17%\n"
        f"{ORDER_REASON}"
    )


async def test_a_doubtful_starter_raises_the_p_needed_of_the_sub_who_would_replace_him(
    bot: BotHarness,
) -> None:
    alice = await advised_member(bot, XP, doubtful=[203])

    await alice.send("/bench")

    # Only a defender can replace Backline in a back three. Tackleton, first on the bench:
    # 1 - 0.885^9 x 0.664 = 78%, up from 70%.
    assert "1. Tackleton · 3.4 xP if he plays · P(needed) 78%\n" in alice.last_reply
    assert "3. Sparesby · 2.3 xP if he plays · P(needed) 25%\n" in alice.last_reply
    assert "Warning" not in alice.last_reply


async def test_a_likely_blank_starter_no_autosub_can_cover_is_warned_about(
    bot: BotHarness,
) -> None:
    # Backline and both bench defenders are 25% doubts: in a back three only they could cover.
    alice = await advised_member(bot, XP, chances={203: 25, 206: 25, 207: 25})

    await alice.send("/bench")

    assert alice.last_reply.endswith(
        f"{ORDER_REASON}\n"
        "\n"
        "Warning: Backline has a 22% chance to start, and no sub who is likely to play can "
        "legally replace him."
    )


async def test_likely_blanks_that_outnumber_their_cover_are_warned_about_together(
    bot: BotHarness,
) -> None:
    alice = await advised_member(bot, XP, chances={203: 25, 204: 25, 206: 25})

    await alice.send("/bench")

    assert alice.last_reply.endswith(
        "\n\nWarning: your subs who are likely to play can replace only 1 of Backline (22% "
        "chance to start) and Wallace (22%)."
    )


async def test_after_a_free_hit_the_bench_comes_from_the_squad_the_team_goes_back_to(
    bot: BotHarness,
) -> None:
    free_hit = json.loads(your_gw10_squad().body)
    free_hit["active_chip"] = "freehit"
    for pick in free_hit["picks"]:
        if pick["element"] == 212:
            pick["element"] = 101
    bot.fpl.respond("entry/1001/event/10/picks/", answer(free_hit))
    bot.fpl.respond("entry/1001/event/9/picks/", your_gw10_squad(gameweek=9))
    alice = await advised_member(bot, {101: 8.0, 212: 6.0})

    await alice.send("/bench")

    assert alice.last_reply.startswith(
        "Bench · GW11 · based on your GW9 Squad · xP model: Baseline\n"
        "You played a Free Hit in GW10, so this uses the GW9 Squad your team goes back to.\n"
        "FPL hides GW11 picks until the deadline (Sat 21 Nov 11:00 your time), so changes you've "
        "made since GW10 don't show yet.\n"
        "\n"
        "XI ("
    )
    assert "Strikewell 6.0" in alice.last_reply
    assert "Testkeeper" not in alice.last_reply
