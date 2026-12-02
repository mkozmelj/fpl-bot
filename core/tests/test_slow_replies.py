"""``/why`` and ``/note`` wait for Claude, up to 20 seconds, without holding other chats up.

``chat.post`` delivers an update as Telegram's queue does (one at a time) without waiting for a
reply that is still being worked out.
"""

from datetime import UTC, datetime, timedelta

from fplbot.explain.fake import Slow
from tests.advice_world import advised_member
from tests.harness import BotHarness
from tests.test_captain import CLEAR
from tests.test_member_notes import KNOCK, NOTHING, reading, second_member
from tests.test_why import CAPTAIN_PROSE

SLOWLY = timedelta(seconds=19)


async def test_a_slow_why_or_note_holds_no_other_chat_and_its_own_chat_stays_in_order(
    bot: BotHarness,
) -> None:
    await bot.give_claude_key()
    alice = await advised_member(bot, CLEAR, doubtful=[210])
    bob = await second_member(bot)
    for command, answer, in_the_reply in (
        ("/why", CAPTAIN_PROSE, CAPTAIN_PROSE),
        (f"/note {KNOCK}", NOTHING, "Noted for GW11"),
    ):
        bot.claude.respond(Slow(19, answer))
        had = len(alice.replies)
        started = bot.clock.now()

        await alice.post(command)
        await alice.post("/help")
        await bob.send("/captain")

        assert bob.last_reply.startswith("Captain · GW11")
        assert bot.clock.now() == started
        assert alice.replies[had:] == []

        await bot.advance(SLOWLY)

        slow, help_ = alice.replies[had:]
        assert in_the_reply in slow
        assert "/leave" in help_


async def test_a_members_caps_hold_when_commands_arrive_before_claude_answers(
    bot: BotHarness,
) -> None:
    await bot.give_claude_key()
    alice = await advised_member(bot, CLEAR, doubtful=[210])
    bot.claude.respond(Slow(19, NOTHING))

    for _ in range(4):
        await alice.post(f"/note {KNOCK}")
    await bot.advance(4 * SLOWLY)

    assert len(bot.claude.requests) == 3
    assert alice.last_reply.startswith("You've used your 3 notes for GW11.")

    bot.claude.respond(Slow(19, CAPTAIN_PROSE))
    for _ in range(6):
        await alice.post("/why")
    await bot.advance(6 * SLOWLY)

    assert len(bot.claude.requests) == 3 + 5
    assert not alice.last_reply.endswith(CAPTAIN_PROSE)


async def test_calls_in_flight_count_towards_the_months_ceiling(bot: BotHarness) -> None:
    # Each answer costs 600 tokens. A second call while the first is unanswered could pass the
    # ceiling by more than one call, so it isn't made.
    await bot.give_claude_key(monthly_token_limit=1000)
    alice = await advised_member(bot, CLEAR, doubtful=[210])
    bob = await second_member(bot)
    bot.claude.respond(Slow(19, CAPTAIN_PROSE))
    told = len(bot.owner.replies)

    await alice.post("/why")
    await bob.send("/why")

    assert bob.last_reply.startswith("Captain · GW11")
    assert not bob.last_reply.endswith(CAPTAIN_PROSE)
    assert len(bot.claude.requests) == 1
    assert bot.owner.replies[told:] == []  # not reached yet

    await bot.advance(SLOWLY)
    assert alice.last_reply.endswith(CAPTAIN_PROSE)
    await bob.send("/why")

    assert bob.last_reply.endswith(CAPTAIN_PROSE)
    assert len(bot.claude.requests) == 2


async def test_a_note_overtaken_by_the_deadline_stores_nothing_and_says_so(
    bot: BotHarness,
) -> None:
    await bot.give_claude_key()
    alice = await advised_member(bot, CLEAR, doubtful=[210])
    bob = await second_member(bot)
    bot.clock.move_to(datetime(2026, 11, 21, 10, 59, 50, tzinfo=UTC))
    bot.claude.respond(Slow(19, reading()))

    await alice.post(f"/note {KNOCK}")
    await bot.advance(timedelta(seconds=11))  # the GW11 deadline passes
    await bob.send("/note")  # which drops the expired notes
    await bot.advance(SLOWLY)

    assert alice.last_reply == (
        "That Gameweek's notes were cleared away while I was reading yours, so nothing from it "
        "is stored. Send it again if it still applies."
    )
    assert "pulled up" not in await bot.database_text()
