"""Ticket 51: ``/captain`` for the Overall rank Goal, on the shared advice basis.

See ``advice_world.py`` for the clock, the clubs, team 1001's Squad and how each Footballer's xP
is chosen.
"""

from tests.advice_world import advised_member
from tests.harness import BotHarness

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
    "Evidence: the highest xP among your starters in a different match with at least an 85% "
    "chance to start (89%)."
)


async def test_a_clear_captain_shows_the_top_3_with_xp_and_evidence(bot: BotHarness) -> None:
    alice = await advised_member(bot, CLEAR, doubtful=[210])

    await alice.send("/captain")

    assert alice.last_reply == CLEAR_ADVICE
