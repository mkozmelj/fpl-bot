"""Ticket 57: ``/note``, a Member's own team news, through the delivery seam.

Claude is the scriptable fake; ``bot.give_claude_key()`` gives the bot a key. See
``advice_world.py`` for the clock (Thu 19 Nov 2026 18:00 UTC; GW11's deadline is Sat 21 Nov
11:00 UTC), team 1001's Squad and how each Footballer's xP is chosen. Notes are Claude-derived,
so they change advice only with ``claude_overrides_live`` on.
"""

import json
import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import psycopg

from fplbot.explain.api import ClaudeApiError
from tests.advice_world import advised_member
from tests.harness import BotHarness, Chat, canned_fpl_response
from tests.test_captain import CLEAR, elite_captains
from tests.test_league import member_with_goal
from tests.test_member_backup import decrypted, nightly_backup, rows_of, scratch_database
from tests.test_mini_league_captain import LEADING, member_in_league, rival_squad
from tests.test_rivals import your_gw10_squad
from tests.test_season_rollover import new_season_shows, rolled_over, rows

__all__ = ["scratch_database"]  # a fixture

STRIKEWELL = 212
KNOCK = "Hearing Strikewell pulled up in training and will not start"
OUT = "Strikewell: chance to start −90 points, minutes if he starts −10 (medium confidence)"
TESTING = "Recorded for testing: notes don't change your advice yet."
LIVE = (
    "Your notes change your advice only (/captain, /bench, /gap, /rivals), until the GW11 "
    "deadline (Sat 21 Nov 11:00 your time)."
)
APPLIED = "Includes your /note team news (your advice only)."
AFTER_GW11_DEADLINE = datetime(2026, 11, 21, 12, 0, tzinfo=UTC)


def reading(footballer: int = STRIKEWELL, *, start: float = -0.9, minutes: float = -10) -> str:
    change = {
        "footballer_id": footballer,
        "minutes_change": minutes,
        "start_probability_change": start,
        "confidence": "medium",
    }
    return json.dumps({"overrides": [change]})


NOTHING = json.dumps({"overrides": []})


async def notes_bot(bot: BotHarness, *, live: bool = False) -> None:
    bot.claude_overrides_live = live
    await bot.give_claude_key()


async def second_member(bot: BotHarness) -> Chat:
    """Team 1002's Member with the same GW10 Squad as team 1001."""
    bot.fpl.respond("entry/1002/event/10/picks/", your_gw10_squad())
    return await member_with_goal(bot, user_id=2002, team_id=1002)


async def ask(chat: Chat, command: str) -> str:
    await chat.send(command)
    return chat.last_reply


# --- The command: recording, listing, clearing and limits ---


async def test_a_note_is_recorded_for_testing_while_claude_overrides_are_off(
    bot: BotHarness,
) -> None:
    await notes_bot(bot)
    alice = await advised_member(bot, CLEAR)
    before = await ask(alice, "/captain")
    bot.claude.respond(reading())

    reply = await ask(alice, f"/note {KNOCK}")

    assert reply == f"Noted for GW11 (1 of 3 used this Gameweek).\n{OUT}\n{TESTING}"
    assert await ask(alice, "/captain") == before
    assert await ask(alice, "/note") == f"Your notes for GW11:\n1. {KNOCK}\n   {OUT}\n{TESTING}"


async def test_note_alone_lists_and_note_clear_removes_without_giving_notes_back(
    bot: BotHarness,
) -> None:
    await notes_bot(bot)
    alice = await advised_member(bot, CLEAR)
    empty = (
        "You have no notes for GW11. Send /note followed by team news that names a "
        "Footballer (at most 500 characters)."
    )
    assert await ask(alice, "/note") == empty

    bot.claude.respond(reading(), NOTHING)
    await alice.send(f"/note\n{KNOCK}")  # pasted on a new line
    second = await ask(alice, "/note Dribbleton trained as normal")
    assert second == (
        "Noted for GW11 (2 of 3 used this Gameweek).\n"
        f"I read no change to anyone's minutes from it.\n{TESTING}"
    )

    cleared = await ask(alice, "/note clear")

    assert cleared == (
        "Removed your notes for GW11. 2 of 3 used this Gameweek: clearing doesn't give any back."
    )
    assert await ask(alice, "/note") == empty
    stored = await bot.database_text()
    assert "pulled up" not in stored
    assert rows(stored, "member_note_overrides") == []


async def test_a_note_longer_than_500_characters_is_refused_and_not_counted(
    bot: BotHarness,
) -> None:
    await notes_bot(bot)
    alice = await advised_member(bot, CLEAR)
    bot.claude.respond(NOTHING)
    longest = "Strikewell " + "x" * 489

    assert await ask(alice, f"/note {longest}y") == (
        "That note is 501 characters; the limit is 500. Shorten it and send it again."
    )
    assert bot.claude.requests == []
    assert (await ask(alice, f"/note {longest}")).startswith("Noted for GW11 (1 of 3 used")


async def test_a_fourth_note_in_a_gameweek_is_refused_until_the_next_deadline(
    bot: BotHarness,
) -> None:
    await notes_bot(bot)
    alice = await advised_member(bot, CLEAR)
    bot.claude.respond(NOTHING)
    for _ in range(3):
        await alice.send(f"/note {KNOCK}")

    assert await ask(alice, f"/note {KNOCK}") == (
        "You've used your 3 notes for GW11. You can add more after its deadline."
    )
    assert len(bot.claude.requests) == 3

    bot.clock.move_to(AFTER_GW11_DEADLINE)
    assert (await ask(alice, f"/note {KNOCK}")).startswith("Noted for GW12 (1 of 3 used")


async def test_a_note_claude_cannot_read_stores_nothing_but_uses_one_up(
    bot: BotHarness,
) -> None:
    await notes_bot(bot)
    alice = await advised_member(bot, CLEAR)
    # A failed call, then a reply about a Footballer the note doesn't name: dropped whole.
    bot.claude.respond(ClaudeApiError("http-529"), reading(209))

    for used in (1, 2):
        assert await ask(alice, f"/note {KNOCK}") == (
            "I couldn't read that note, so nothing from it is stored. "
            f"({used} of 3 used this Gameweek.)"
        )

    assert (await ask(alice, "/note")).startswith("You have no notes for GW11.")
    assert "pulled up" not in await bot.database_text()


async def test_a_note_naming_no_footballer_asks_claude_nothing(bot: BotHarness) -> None:
    await notes_bot(bot)
    alice = await advised_member(bot, CLEAR)

    assert await ask(alice, "/note the keeper looked shaky") == (
        "I couldn't find a Footballer's name in that note. Name who it's about, as FPL spells "
        "him, and send it again."
    )
    assert bot.claude.requests == []


async def test_without_an_api_key_notes_are_not_available(bot: BotHarness) -> None:
    alice = await bot.active_member(2001, 1001)

    for command in ("/note", f"/note {KNOCK}"):
        assert await ask(alice, command) == "Notes aren't available on this bot."
    assert bot.claude.requests == []


async def test_note_clear_removes_the_text_even_without_a_key_or_while_a_new_season_waits(
    bot: BotHarness,
) -> None:
    await notes_bot(bot, live=True)
    alice = await advised_member(bot, CLEAR)
    bob = await second_member(bot)
    bot.claude.respond(reading())
    await alice.send(f"/note {KNOCK}")
    await bob.send("/note Strikewell trained alone")
    # The owner takes the key away: PRIVACY.md still promises that /note clear removes the text.
    await bot.restart(config=replace(bot.config, anthropic_api_key=None))

    assert await ask(alice, "/note clear") == (
        "Removed any note text you had stored. Notes aren't available on this bot."
    )

    stored = await bot.database_text()
    assert "pulled up" not in stored
    assert "trained alone" in stored  # another Member's note is untouched
    assert len(rows(stored, "member_note_overrides")) == 1
    assert APPLIED not in await ask(alice, "/captain")

    await new_season_shows(bot)

    assert await ask(bob, "/note clear") == (
        "Removed any note text you had stored. Notes aren't available on this bot."
    )
    assert "trained alone" not in await bot.database_text()


async def test_the_prompt_names_only_the_note_and_candidate_footballers_and_nothing_is_logged(
    bot: BotHarness,
) -> None:
    await notes_bot(bot)
    alice = await member_in_league(
        bot, LEADING, CLEAR, {3001: rival_squad(102), 3002: rival_squad(102)}
    )
    bot.claude.respond(reading())

    await alice.send(f"/note {KNOCK}")

    [request] = bot.claude.requests
    data = json.loads(request.prompt.split("\n\nData:\n", 1)[1])
    assert data == {
        "note": KNOCK,
        "footballers": [
            {
                "footballer_id": STRIKEWELL,
                "name": "Strikewell",
                "full_name": "Sol Strikewell",
                "club": "EAS",
            }
        ],
    }
    for secret in ("Alex", "Aces", "Office", "Dave", "Priya", "Member"):
        assert secret not in request.prompt
    assert not set(re.findall(r"\d+", request.prompt)) & {"2001", "1001", "501", "3001"}
    logged = "\n".join(bot.logs)
    assert "pulled up" not in logged
    assert "Strikewell" not in logged


# --- The overlay on advice ---


async def test_a_live_note_changes_that_members_advice_and_nobody_elses(
    bot: BotHarness,
) -> None:
    await notes_bot(bot, live=True)
    alice = await advised_member(bot, CLEAR)
    bob = await second_member(bot)
    await elite_captains(bot, "10k", {101: 0.2})
    commands = ("/captain", "/bench", "/gap")
    before = {command: await ask(bob, command) for command in commands}
    for command in commands:
        assert await ask(alice, command) == before[command]
    shared = await shared_rows(bot)
    bot.claude.respond(reading())

    reply = await ask(alice, f"/note {KNOCK}")

    assert reply == f"Noted for GW11 (1 of 3 used this Gameweek).\n{OUT}\n{LIVE}"
    captain = await ask(alice, "/captain")
    assert APPLIED in captain
    assert "1. Dribbleton (C) · 5.2 xP" in captain
    assert "Strikewell ·" not in captain
    bench = await ask(alice, "/bench")
    assert APPLIED in bench
    line_up, subs = bench.split("Bench, in order:")
    assert "Strikewell" not in line_up
    assert "Strikewell" in subs
    gap = await ask(alice, "/gap")
    assert APPLIED in gap
    assert "Strikewell" in before["/gap"]
    assert gap != before["/gap"]
    for command in commands:
        assert await ask(bob, command) == before[command]
    # Notes never enter the shared job or its tables.
    await run_morning_again(bot)
    assert await shared_rows(bot) == shared


async def shared_rows(bot: BotHarness) -> tuple[list[str], list[float]]:
    run = await bot.app.xp_store.current_run("2026-27")
    assert run is not None
    fixtures = await bot.app.xp_store.fixtures(run.id)
    overrides = rows(await bot.database_text(), "scout_overrides")
    return overrides, [f.baseline_xp for f in fixtures]


async def run_morning_again(bot: BotHarness) -> None:
    await bot.advance(timedelta(days=1))  # Fri 20 Nov, still before the GW11 deadline
    assert await bot.run_job("xp", bot.app.xp.morning(bot.clock.now().date()))


async def test_a_live_note_changes_the_rival_gap(bot: BotHarness) -> None:
    await notes_bot(bot, live=True)
    alice = await member_in_league(
        bot, LEADING, CLEAR, {3001: rival_squad(102), 3002: rival_squad(102)}
    )
    before = await ask(alice, "/rivals")
    assert "Strikewell" in before
    bot.claude.respond(reading(start=-1))
    await alice.send(f"/note {KNOCK}")

    after = await ask(alice, "/rivals")

    assert APPLIED in after
    assert "Strikewell" not in after


async def test_a_note_expires_at_the_next_deadline(bot: BotHarness) -> None:
    await notes_bot(bot, live=True)
    alice = await advised_member(bot, CLEAR)
    bob = await second_member(bot)
    bot.claude.respond(reading())
    await alice.send(f"/note {KNOCK}")
    assert await ask(alice, "/captain") != await ask(bob, "/captain")

    bot.clock.move_to(AFTER_GW11_DEADLINE)

    assert (await ask(alice, "/note")).startswith("You have no notes for GW12.")
    captain = await ask(alice, "/captain")
    assert captain.startswith("Captain · GW12")
    assert APPLIED not in captain
    bot.claude_overrides_live = False
    await bot.restart()
    assert await ask(alice, "/captain") == captain


async def test_clearing_a_live_note_restores_the_advice(
    bot: BotHarness,
) -> None:
    await notes_bot(bot, live=True)
    alice = await advised_member(bot, CLEAR)
    before = await ask(alice, "/captain")
    bot.claude.respond(reading())
    await alice.send(f"/note {KNOCK}")
    assert await ask(alice, "/captain") != before

    await alice.send("/note clear")

    assert await ask(alice, "/captain") == before


async def test_advice_says_so_when_a_live_note_cannot_be_applied(bot: BotHarness) -> None:
    await notes_bot(bot, live=True)
    alice = await advised_member(bot, CLEAR)
    before = await ask(alice, "/captain")
    bot.claude.respond(reading())
    await alice.send(f"/note {KNOCK}")
    await bot.restart()  # no bootstrap-static in memory any more
    bot.fpl.respond("bootstrap-static/", canned_fpl_response("403-forbidden"))

    captain = await ask(alice, "/captain")

    couldnt = "I couldn't apply your /note team news just now, so this is without it."
    assert couldnt in captain
    assert captain.replace(f"\n{couldnt}", "") == before


# --- Member data ---


async def test_leave_deletes_notes_and_their_overlay(bot: BotHarness) -> None:
    await notes_bot(bot)
    alice = await advised_member(bot, CLEAR)
    bot.claude.respond(reading())
    await alice.send(f"/note {KNOCK}")
    stored = await bot.database_text()
    assert len(rows(stored, "member_notes")) == 1
    assert len(rows(stored, "member_note_overrides")) == 1

    await alice.send("/leave")
    await alice.press("Delete my data")

    stored = await bot.database_text()
    assert rows(stored, "member_notes") == []
    assert rows(stored, "member_note_overrides") == []


async def test_the_member_backup_restores_notes_and_their_overlay(
    bot: BotHarness, scratch_database: str
) -> None:
    await notes_bot(bot)
    alice = await advised_member(bot, CLEAR)
    bot.claude.respond(reading())
    await alice.send(f"/note {KNOCK}\nsays a friend's \\ cousin")

    assert await nightly_backup(bot)

    [backup] = bot.owner.documents
    with psycopg.connect(scratch_database, autocommit=True) as restored:
        restored.execute(decrypted(backup).encode())
    for table in ("member_notes", "member_note_overrides"):
        assert rows_of(scratch_database, table) == rows_of(bot.config.database_url, table)
        assert len(rows_of(scratch_database, table)) == 1


async def test_rollover_clears_notes(bot: BotHarness) -> None:
    await notes_bot(bot)
    alice = await advised_member(bot, CLEAR)
    bot.claude.respond(reading())
    await alice.send(f"/note {KNOCK}")

    await new_season_shows(bot)
    await rolled_over(bot)

    stored = await bot.database_text()
    assert rows(stored, "member_notes") == []
    assert rows(stored, "member_note_overrides") == []
