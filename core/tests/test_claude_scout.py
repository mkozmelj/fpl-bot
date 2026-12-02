"""Ticket 56: the once-a-Gameweek Scout that asks Claude about the news the regex can't read.

It runs inside the deadline -90 xP run, before advice is computed. The default clock is Thursday
19 Nov 2026 18:00 UTC: GW11's deadline is Sat 21 Nov 11:00 UTC and GW12's 28 Nov 11:00 UTC.
"""

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from fplbot.explain.api import ClaudeApiError
from fplbot.sources.fpl import FplResponse
from fplbot.store.scout import ScoutOverrideRow
from tests.harness import BotHarness, fpl_fixture

SEASON = "2026-27"
STRIKEWELL, BENCHWOOD = 212, 202  # of clubs 3 and 2, who play GW11
KNOCK = "Being assessed after a knock"  # no template the regex knows
LATE = "Manager says he will be given until Saturday"
GW11_RUN = datetime(2026, 11, 21, 9, 30, tzinfo=UTC)
GW12_RUN = datetime(2026, 11, 28, 9, 30, tzinfo=UTC)


def with_news(bot: BotHarness, news: dict[int, str], *, final: int = 10) -> None:
    """``bootstrap-static`` shows each Footballer of ``news`` doubtful with that text and no
    chance of playing; Gameweeks up to ``final`` are finished and checked."""
    bootstrap = json.loads(fpl_fixture("bootstrap-static/").body)
    for element in bootstrap["elements"]:
        if element["id"] in news:
            element.update(
                status="d",
                news=news[element["id"]],
                chance_of_playing_this_round=None,
                chance_of_playing_next_round=None,
            )
    for event in bootstrap["events"]:
        if event["id"] <= final:
            event.update(finished=True, data_checked=True)
    body = json.dumps(bootstrap).encode()
    bot.fpl.respond(
        "bootstrap-static/", FplResponse(200, body, {"content-type": "application/json"})
    )


def change(footballer: int, *, start: float = -0.4, minutes: float = -10) -> dict[str, Any]:
    return {
        "footballer_id": footballer,
        "minutes_change": minutes,
        "start_probability_change": start,
        "confidence": "medium",
    }


def reply(*changes: dict[str, Any]) -> str:
    return json.dumps({"overrides": list(changes)})


async def ready(bot: BotHarness, moment: datetime) -> None:
    bot.clock.move_to(moment)
    assert await bot.run_job("reference", bot.app.reference.refresh)


async def deadline_run(bot: BotHarness, gameweek: int = 11) -> None:
    assert await bot.run_job("xp", bot.app.xp.before_deadline(gameweek))


async def claude_rows(bot: BotHarness) -> list[ScoutOverrideRow]:
    return await bot.app.scout_store.overrides(SEASON, "claude")


async def scout_line(bot: BotHarness) -> str:
    await bot.owner.send("/status")
    [line] = [line for line in bot.owner.last_reply.splitlines() if line.startswith("Scout")]
    return line


async def done(bot: BotHarness, gameweek: int = 11) -> bool:
    return await bot.app.completions.done("scout", SEASON, f"gw{gameweek}")


def sent_data(prompt: str) -> Any:
    return json.loads(prompt.split("\n\nData:\n")[1])


async def test_without_leftovers_claude_is_not_asked(bot: BotHarness) -> None:
    await bot.give_claude_key()
    with_news(bot, {STRIKEWELL: "Knee injury - Unknown return date"})
    await ready(bot, GW11_RUN)
    assert await scout_line(bot) == "Scout: not run yet · calls today: 0"

    await deadline_run(bot)

    assert bot.claude.requests == []
    assert await done(bot)
    assert await claude_rows(bot) == []
    assert await scout_line(bot) == (
        "Scout (GW11): 0 news leftovers · 0 Claude overrides · calls today: 0"
    )


async def test_leftovers_go_to_claude_once_and_only_into_the_shadow(bot: BotHarness) -> None:
    await bot.give_claude_key()
    with_news(bot, {BENCHWOOD: KNOCK, STRIKEWELL: "Knee injury - Unknown return date"})
    bot.claude.respond(reply(change(BENCHWOOD)))
    await ready(bot, GW11_RUN)

    await deadline_run(bot)

    [request] = bot.claude.requests
    assert sent_data(request.prompt) == {
        "news": [
            {"footballer_id": BENCHWOOD, "name": "Benchwood", "club": "Southport Rovers"}
            | {"news": KNOCK}
        ]
    }
    assert await claude_rows(bot) == [
        ScoutOverrideRow(
            BENCHWOOD, 11, start_probability_change=-0.4, minutes_change=-10, confidence="medium"
        )
    ]
    [moved] = [r for r in await bot.app.scout_store.shadow(SEASON) if r.footballer_id == BENCHWOOD]
    assert moved.xmins_claude < moved.xmins_regex == moved.xmins_none
    current = await bot.app.xp_reader.current(SEASON)
    assert current is not None  # switched off: advice is as without Claude
    assert round(current.xp_in(11)[BENCHWOOD], 3) == round(moved.xp_none, 3)
    assert await scout_line(bot) == (
        "Scout (GW11): 1 news leftover · 1 Claude override · calls today: 1"
    )

    await bot.restart()
    await deadline_run(bot)
    assert await bot.run_job("scout", bot.app.leftover_scout.job(11))

    assert len(bot.claude.requests) == 1
    assert len(await claude_rows(bot)) == 1

    bot.clock.move_to(GW11_RUN + timedelta(days=1))
    assert await scout_line(bot) == (
        "Scout (GW11): 1 news leftover · 1 Claude override · calls today: 0"
    )


async def test_switched_on_the_deadline_advice_already_has_claudes_overrides(
    bot: BotHarness,
) -> None:
    bot.claude_overrides_live = True
    await bot.give_claude_key()
    with_news(bot, {BENCHWOOD: KNOCK})
    bot.claude.respond(reply(change(BENCHWOOD)))
    await ready(bot, GW11_RUN)

    await deadline_run(bot)

    [moved] = [r for r in await bot.app.scout_store.shadow(SEASON) if r.footballer_id == BENCHWOOD]
    current = await bot.app.xp_reader.current(SEASON)
    assert current is not None
    assert round(current.xp_in(11)[BENCHWOOD], 3) == round(moved.xp_claude, 3)


async def test_only_news_changed_since_the_last_deadline_is_sent(bot: BotHarness) -> None:
    await bot.give_claude_key()
    with_news(bot, {STRIKEWELL: KNOCK, BENCHWOOD: KNOCK})
    await ready(bot, datetime(2026, 11, 20, 12, 0, tzinfo=UTC))
    assert await bot.run_job("news-log", bot.app.price_archive.news_job())  # before GW11's
    with_news(bot, {STRIKEWELL: KNOCK, BENCHWOOD: LATE}, final=11)
    bot.claude.respond(reply())
    await ready(bot, GW12_RUN)

    await deadline_run(bot, 12)

    [request] = bot.claude.requests
    assert [(n["footballer_id"], n["news"]) for n in sent_data(request.prompt)["news"]] == [
        (BENCHWOOD, LATE)
    ]
    assert await scout_line(bot) == (
        "Scout (GW12): 1 news leftover · 0 Claude overrides · calls today: 1"
    )


@pytest.mark.parametrize(
    "answer",
    [
        reply(change(BENCHWOOD), change(STRIKEWELL)),  # an ID that was not in the input
        reply(change(BENCHWOOD, start=-1.5)),  # out of range
        reply(change(BENCHWOOD) | {"note": "x"}),  # not the schema
        ClaudeApiError("overloaded"),
    ],
    ids=["unknown-id", "out-of-range", "extra-key", "api-error"],
)
async def test_a_bad_reply_is_dropped_whole_and_not_retried(
    bot: BotHarness, answer: str | ClaudeApiError
) -> None:
    await bot.give_claude_key()
    with_news(bot, {BENCHWOOD: KNOCK})
    bot.claude.respond(answer, reply(change(BENCHWOOD)))
    await ready(bot, GW11_RUN)

    await deadline_run(bot)

    assert len(bot.claude.requests) == 1
    assert await claude_rows(bot) == []
    assert await done(bot)
    assert await scout_line(bot) == (
        "Scout (GW11): 1 news leftover · 0 Claude overrides · calls today: 1"
    )
    assert KNOCK not in "\n".join(bot.logs)


async def test_without_a_key_the_job_completes_with_no_overrides(bot: BotHarness) -> None:
    with_news(bot, {BENCHWOOD: KNOCK})
    await ready(bot, GW11_RUN)

    await deadline_run(bot)

    assert bot.claude.requests == []
    assert await done(bot)
    assert await claude_rows(bot) == []
    assert await scout_line(bot) == (
        "Scout (GW11): 1 news leftover · 0 Claude overrides · calls today: 0"
    )
