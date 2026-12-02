"""Ticket 55: ``/why``, Claude's paragraph under the templated advice, through the delivery seam.

Claude is the scriptable fake (``bot.claude``); ``bot.give_claude_key()`` restarts the bot with
an API key, without which it never calls Claude. See ``advice_world.py`` for the clock, team
1001's Squad and how each Footballer's xP is chosen.
"""

import re
from datetime import timedelta

import pytest
from sqlalchemy import text

from fplbot.explain.api import ClaudeApiError, ClaudeReply
from fplbot.explain.fake import FakeAnswer, Slow
from tests.advice_world import advised_member
from tests.harness import BotHarness, Chat
from tests.test_bench import XP as BENCH_XP
from tests.test_captain import CLEAR, TIE, elite_captains
from tests.test_mini_league_captain import member_in_league, rival_squad
from tests.test_season_rollover import rows

CAPTAIN_PROSE = (
    "Strikewell is the pick on 6.0 xP, 0.8 ahead of Dribbleton. Fakesson, with an 89% chance "
    "to start, backs him up as vice-captain on 4.4 xP."
)


async def test_why_appends_claudes_paragraph_to_the_captain_advice(bot: BotHarness) -> None:
    await bot.give_claude_key()
    alice = await advised_member(bot, CLEAR, doubtful=[210])
    bot.claude.respond(CAPTAIN_PROSE)

    await alice.send("/captain")
    await alice.send("/why")
    await alice.send("/why captain")

    template = alice.replies[-3]
    assert template.startswith("Captain · GW11")
    assert alice.replies[-2:] == [f"{template}\n\n{CAPTAIN_PROSE}"] * 2


BENCH_PROSE = (
    "A 3-5-2 gives your XI 57.0 xP. Tackleton comes first off the bench because his P(needed) "
    "is 70%."
)
GAP_PROSE = (
    "Against the top 10k you gain with Fakesson and give up ground by leaving out Testkeeper, "
    "whom 90% of them start."
)


async def test_why_explains_the_bench_and_the_gap_under_their_templates(bot: BotHarness) -> None:
    await bot.give_claude_key()
    alice = await advised_member(bot, BENCH_XP | {101: 4.0})
    await elite_captains(bot, "10k", {101: 0.9, 208: 0.1})
    bot.claude.respond(BENCH_PROSE, GAP_PROSE)

    for command, why, prose in (
        ("/bench", "/why bench", BENCH_PROSE),
        ("/gap", "/why gap", GAP_PROSE),
    ):
        await alice.send(command)
        await alice.send(why)

        template, explained = alice.replies[-2:]
        assert explained == f"{template}\n\n{prose}"


async def captain_template(bot: BotHarness, alice: Chat) -> str:
    await alice.send("/captain")
    return alice.last_reply


async def whys_that_fall_back(bot: BotHarness, alice: Chat, answers: list[FakeAnswer]) -> None:
    """Each scripted answer gets the template alone: nothing of it, and nothing about why."""
    template = await captain_template(bot, alice)
    for answer in answers:
        asked = len(bot.claude.requests)
        bot.claude.respond(answer)

        await alice.send("/why")

        assert alice.last_reply == template, answer
        assert len(bot.claude.requests) == asked + 1, "asked once, never retried"


async def test_an_error_or_a_slow_or_cut_off_answer_gives_the_plain_template(
    bot: BotHarness,
) -> None:
    await bot.give_claude_key()
    alice = await advised_member(bot, CLEAR, doubtful=[210])
    started = bot.clock.now()

    await whys_that_fall_back(
        bot,
        alice,
        [
            ClaudeApiError("http-400"),  # e.g. the Console spend limit
            Slow(21, CAPTAIN_PROSE),
            ClaudeReply(CAPTAIN_PROSE, 500, 4000, complete=False),
        ],
    )
    assert timedelta(seconds=20) <= bot.clock.now() - started < timedelta(seconds=21)

    bot.claude.respond(Slow(19, CAPTAIN_PROSE))
    await alice.send("/why")
    assert alice.last_reply.endswith(CAPTAIN_PROSE)
    assert bot.owner.replies[1:] == []


@pytest.mark.parametrize(
    "answers",
    [
        pytest.param(
            [
                "Strikewell is the pick on 7.5 xP.",
                "Strikewell leads the others by seven points.",
                "Strikewell is the pick. " * 31,  # 124 words
            ],
            id="numbers-and-length",
        ),
        pytest.param(
            [
                "Strikewell is the pick, though Testkeeper would also do.",  # in FPL, not here
                "Strikewell is the pick, as even Haaland can't match him.",  # not in FPL
                "Testkeeper would also do.",
            ],
            id="footballers",
        ),
    ],
)
async def test_a_failed_numbers_guard_gives_the_plain_template(
    bot: BotHarness, answers: list[FakeAnswer]
) -> None:
    await bot.give_claude_key()
    alice = await advised_member(bot, CLEAR, doubtful=[210])

    await whys_that_fall_back(bot, alice, answers)


async def test_without_a_key_claude_is_never_asked_and_why_is_the_template(
    bot: BotHarness,
) -> None:
    alice = await advised_member(bot, CLEAR, doubtful=[210])
    bot.claude.respond(CAPTAIN_PROSE)
    template = await captain_template(bot, alice)

    await alice.send("/why")

    assert alice.last_reply == template
    assert bot.claude.requests == []


async def test_the_sixth_why_of_a_uk_day_gets_the_template_until_uk_midnight(
    bot: BotHarness,
) -> None:
    await bot.give_claude_key()
    alice = await advised_member(bot, CLEAR, doubtful=[210])
    bot.claude.respond(CAPTAIN_PROSE)
    template = await captain_template(bot, alice)

    for _ in range(6):
        await alice.send("/why")
    # The cap counts across a restart, and until midnight in the UK.
    await bot.advance(timedelta(hours=5, minutes=50))
    await bot.restart()
    await alice.send("/why bench")

    explained = f"{template}\n\n{CAPTAIN_PROSE}"
    assert alice.replies[-7:-1] == [explained] * 5 + [template]
    assert alice.last_reply.startswith("Bench · GW11")
    assert CAPTAIN_PROSE not in alice.last_reply
    assert len(bot.claude.requests) == 5

    await bot.advance(timedelta(minutes=10))
    await alice.send("/why")

    assert alice.last_reply.endswith(CAPTAIN_PROSE)


async def test_at_the_monthly_token_ceiling_claude_is_off_and_the_owner_told_once(
    bot: BotHarness,
) -> None:
    # Each scripted answer costs 600 tokens: the second call reaches the ceiling.
    await bot.give_claude_key(monthly_token_limit=1000)
    alice = await advised_member(bot, CLEAR, doubtful=[210])
    bot.claude.respond(CAPTAIN_PROSE)
    template = await captain_template(bot, alice)
    told = len(bot.owner.replies)

    for _ in range(3):
        await alice.send("/why")
    await bot.restart()
    await alice.send("/why")

    explained = f"{template}\n\n{CAPTAIN_PROSE}"
    assert alice.replies[-4:] == [explained, explained, template, template]
    assert len(bot.claude.requests) == 2
    assert bot.owner.replies[told:] == [
        "Claude has used 1,200 tokens this month, reaching the ceiling of 1,000 "
        "(CLAUDE_MONTHLY_TOKEN_LIMIT). It is off until next month, and /why sends the templated "
        "advice meanwhile."
    ]
    await bot.owner.send("/status")
    assert bot.owner.last_reply.endswith(
        "Claude: configured · /why calls today: 2 · tokens this month: 1,200 of 1,000 "
        "(ceiling reached: off until next month)"
    )

    await bot.advance(timedelta(days=12))  # December
    await bot.owner.send("/status")
    assert bot.owner.last_reply.endswith(
        "Claude: configured · /why calls today: 0 · tokens this month: 0 of 1,000"
    )


async def test_the_prompt_carries_no_member_identifier_team_or_league_name(
    bot: BotHarness,
) -> None:
    await bot.give_claude_key()
    async with bot.app.engine.begin() as connection:  # a Member number that stands out
        await connection.execute(text("ALTER SEQUENCE members_id_seq RESTART WITH 7777"))
    table = [
        (1, 1, 540, 3001, "Dave's Dynamos"),
        (2, 2, 531, 3002, "Priya's Picks"),
        (3, 3, 512, 1001, "Alex's Aces"),
        (4, 4, 505, 3004, "Tomo Town"),
        (5, 5, 478, 1002, "Bojan United"),
    ]
    squads = {entry: rival_squad(209) for entry in (3001, 3002, 3004, 1002)}
    alice = await member_in_league(bot, table, TIE, squads)
    await elite_captains(bot, "10k", {101: 0.9, 208: 0.1})

    for command in ("/why captain", "/why bench", "/why gap"):
        await alice.send(command)

    assert "Priya's Picks" in alice.replies[-3]  # the template may name them
    prompts = [request.prompt for request in bot.claude.requests]
    assert len(prompts) == 3
    assert '"tag": "Goal risk"' in prompts[0]
    assert "Strikewell" in prompts[0]
    for prompt in prompts:
        for secret in ("Alex", "Aces", "Dave", "Priya", "Tomo", "Bojan", "Office", "Member"):
            assert secret not in prompt
        numbers = set(re.findall(r"\d+", prompt))
        assert not numbers & {"2001", "1001", "7777", "501", "3001", "3002", "3004", "1002"}
    # Neither prompts nor answers are logged, only counts, token totals and short codes.
    logged = "\n".join(bot.logs)
    assert "Strikewell" not in logged
    assert "Task:" not in logged


async def test_leave_deletes_the_why_count(bot: BotHarness) -> None:
    await bot.give_claude_key()
    alice = await advised_member(bot, CLEAR)
    bot.claude.respond(CAPTAIN_PROSE)
    await alice.send("/why")
    assert len(rows(await bot.database_text(), "why_calls")) == 1

    await alice.send("/leave")
    await alice.press("Delete my data")

    assert rows(await bot.database_text(), "why_calls") == []


async def test_why_without_advice_or_with_an_unknown_topic_asks_claude_nothing(
    bot: BotHarness,
) -> None:
    await bot.give_claude_key()
    alice = await bot.active_member(user_id=2001, team_id=1001)

    await alice.send("/why transfers")
    assert alice.last_reply == (
        "Use /why captain, /why bench or /why gap. /why alone explains the captain."
    )

    await alice.send("/captain")
    await alice.send("/why")
    assert alice.replies[-1] == alice.replies[-2]
    assert bot.claude.requests == []
