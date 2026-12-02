"""Ticket 54: the regex Scout's overrides in every xP run, and the shadow comparison.

The default clock is Thursday 19 Nov 2026 18:00 UTC. GW11's deadline is Sat 21 Nov 11:00 UTC (so
its deadline -90 run is due 09:30) and its one fixture, club 2 v club 3, kicks off at 12:30.
GW12's deadline is 28 Nov; the fixtures here add a GW12 match for club 3 that day.
"""

import json
from datetime import UTC, date, datetime, timedelta
from typing import Any

from fplbot.jobs.runner import Job
from fplbot.prediction.snapshot import Override
from fplbot.sources.fpl import FplResponse, FplSource
from fplbot.store.scout import ScoutOverrideRow, ScoutShadowRow
from tests.harness import BotHarness, fpl_fixture

SEASON = "2026-27"
CLUB_3 = 212  # plays GW11 and the added GW12 match
CLUB_2 = 202  # plays GW11
DEADLINE_RUN = datetime(2026, 11, 21, 9, 30, tzinfo=UTC)
AFTER_GW11 = datetime(2026, 11, 22, 18, 0, tzinfo=UTC)


def json_response(data: Any) -> FplResponse:
    return FplResponse(200, json.dumps(data).encode(), {"content-type": "application/json"})


def with_news(
    bot: BotHarness,
    footballer: int,
    status: str,
    news: str,
    *,
    final: int = 10,
    unread: int | None = None,
) -> None:
    """``bootstrap-static`` shows ``footballer`` flagged ``status`` with ``news`` and no chance
    of playing, and ``unread`` doubtful with news the regex can't read; Gameweeks up to
    ``final`` are finished and checked."""
    bootstrap = json.loads(fpl_fixture("bootstrap-static/").body)
    [element] = [e for e in bootstrap["elements"] if e["id"] == footballer]
    chance = 0 if status in ("i", "s", "u") else None
    element.update(
        status=status,
        news=news,
        chance_of_playing_this_round=chance,
        chance_of_playing_next_round=chance,
    )
    for other in bootstrap["elements"]:
        if other["id"] == unread:
            other.update(status="d", news="Being assessed after a knock")
    for event in bootstrap["events"]:
        if event["id"] <= final:
            event.update(finished=True, data_checked=True)
    bot.fpl.respond("bootstrap-static/", json_response(bootstrap))


def with_a_gw12_match(bot: BotHarness) -> None:
    fixtures = json.loads(fpl_fixture("fixtures/").body)
    [gw11] = [f for f in fixtures if f["id"] == 101]
    fixtures.append(
        gw11
        | {"id": 111, "event": 12, "team_h": 3, "team_a": 1, "kickoff_time": "2026-11-28T12:30:00Z"}
    )
    bot.fpl.respond("fixtures/", json_response(fixtures))


async def with_reference(bot: BotHarness) -> None:
    async def job(fpl: FplSource) -> None:
        await bot.app.reference.refresh(fpl)

    assert await bot.run_job("reference", job)


async def xp_run(bot: BotHarness, job: Job) -> None:
    assert await bot.run_job("xp", job)


async def xmins(bot: BotHarness, footballer: int) -> dict[int, float]:
    """The advice's xMins by Gameweek."""
    current = await bot.app.xp_reader.current(SEASON)
    assert current is not None
    return {row.gameweek: round(row.xmins, 3) for row in current.table.fixtures_of(footballer)}


async def advice_xp(bot: BotHarness) -> dict[int, float]:
    current = await bot.app.xp_reader.current(SEASON)
    assert current is not None
    return current.xp_in(11)


async def claude_says(bot: BotHarness, footballer: int, change: float) -> None:
    """A Claude-derived override for GW11, as the "scout" job stores it."""
    await bot.app.scout.save_claude(
        SEASON, 11, [(Override(footballer, start_probability_change=change), "high")]
    )


async def shadow(bot: BotHarness) -> dict[int, ScoutShadowRow]:
    rows = await bot.app.scout_store.shadow(SEASON)
    assert len({(r.gameweek, r.footballer_id) for r in rows}) == len(rows)
    assert {r.gameweek for r in rows} <= {11}
    return {r.footballer_id: r for r in rows}


# --- Overrides in every run ----------------------------------------------------------------


async def test_a_suspended_footballer_has_no_minutes_for_the_suspended_gameweeks(
    bot: BotHarness,
) -> None:
    with_a_gw12_match(bot)
    with_news(bot, CLUB_3, "s", "Suspended until 29 Nov")
    await with_reference(bot)

    await xp_run(bot, bot.app.xp.morning(date(2026, 11, 19)))

    # Without the override the model would already give him some of GW12.
    assert await xmins(bot, CLUB_3) == {11: 0.0, 12: 0.0}
    stored = await bot.app.scout_store.overrides(SEASON, "regex")
    assert [(r.gameweek, r.footballer_id, r.availability) for r in stored] == [
        (11, CLUB_3, 0.0),
        (12, CLUB_3, 0.0),
    ]


async def test_each_run_replaces_the_regex_overrides_with_the_latest_news(
    bot: BotHarness,
) -> None:
    with_a_gw12_match(bot)
    with_news(bot, CLUB_3, "s", "Suspended until 29 Nov")
    await with_reference(bot)
    await xp_run(bot, bot.app.xp.morning(date(2026, 11, 19)))
    with_news(bot, CLUB_3, "s", "Suspended until 28 Nov")
    await bot.advance(timedelta(hours=14))

    await xp_run(bot, bot.app.xp.morning(date(2026, 11, 20)))

    minutes = await xmins(bot, CLUB_3)
    assert minutes[11] == 0
    assert minutes[12] > 0
    stored = await bot.app.scout_store.overrides(SEASON, "regex")
    assert [(r.gameweek, r.availability) for r in stored] == [(11, 0.0), (12, 1.0)]


# --- Claude-derived overrides --------------------------------------------------------------


async def test_claude_overrides_change_advice_only_once_switched_on(bot: BotHarness) -> None:
    await with_reference(bot)
    await xp_run(bot, bot.app.xp.morning(date(2026, 11, 19)))
    without = await advice_xp(bot)
    await claude_says(bot, CLUB_2, -0.4)

    await xp_run(bot, bot.app.xp.after_final(10))
    switched_off = await advice_xp(bot)
    bot.claude_overrides_live = True
    await bot.restart()
    await bot.advance(timedelta(hours=14))
    await xp_run(bot, bot.app.xp.morning(date(2026, 11, 20)))
    switched_on = await advice_xp(bot)

    assert switched_off == without
    assert switched_on[CLUB_2] < without[CLUB_2]
    assert {f: v for f, v in switched_on.items() if f != CLUB_2} == {
        f: v for f, v in without.items() if f != CLUB_2
    }
    [stored] = await bot.app.scout_store.overrides(SEASON, "claude")
    assert stored == ScoutOverrideRow(CLUB_2, 11, start_probability_change=-0.4, confidence="high")


# --- Shadow --------------------------------------------------------------------------------


async def test_the_deadline_run_shadows_three_ways_and_the_final_gameweek_scores_them(
    bot: BotHarness,
) -> None:
    await bot.give_claude_key()
    knock = {"footballer_id": CLUB_2, "minutes_change": 0, "start_probability_change": -0.4}
    bot.claude.respond(json.dumps({"overrides": [knock | {"confidence": "high"}]}))
    with_news(bot, CLUB_3, "i", "Knee injury - Expected back 21 Nov", unread=CLUB_2)
    bot.clock.move_to(DEADLINE_RUN)
    await with_reference(bot)
    # Recent points, which the Baseline falls back to for a Footballer FPL gives no chance.
    assert await bot.run_job("footballer-stats", bot.app.footballer_stats.backfill_job())

    await xp_run(bot, bot.app.xp.before_deadline(11))
    await xp_run(bot, bot.app.xp.before_deadline(11))  # a rerun

    rows = await shadow(bot)
    # Only the Footballers some override moved.
    assert set(rows) == {CLUB_2, CLUB_3}
    injured, claudes = rows[CLUB_3], rows[CLUB_2]
    assert (injured.xmins_none, injured.xp_none) == (0, 0)
    assert min(injured.xmins_regex, injured.xp_regex) > 0
    assert (injured.xmins_claude, injured.xp_claude) == (injured.xmins_regex, injured.xp_regex)
    assert claudes.xmins_regex == claudes.xmins_none > claudes.xmins_claude
    assert claudes.xp_regex == claudes.xp_none > claudes.xp_claude
    # Advice has the regex override and, switched off, not Claude's.
    advice = await advice_xp(bot)
    assert round(advice[CLUB_3], 3) == round(injured.xp_regex, 3)
    assert round(advice[CLUB_2], 3) == round(claudes.xp_none, 3)
    assert all(r.actual_minutes is None and r.actual_points is None for r in rows.values())

    # GW11 is played and checked.
    with_news(bot, CLUB_3, "a", "", final=11)
    live = json.loads(fpl_fixture("event/10/live/").body)
    played = {CLUB_3: (30, 2), CLUB_2: (90, 6)}
    for element in live["elements"]:
        if element["id"] in played:
            minutes, points = played[element["id"]]
            element["stats"].update(minutes=minutes, total_points=points)
    bot.fpl.respond("event/11/live/", json_response(live))
    bot.clock.move_to(AFTER_GW11)
    await bot.start_scheduling(price_history=False)
    await bot.advance(timedelta(minutes=2))

    scored = await shadow(bot)
    assert {f: (r.actual_minutes, r.actual_points) for f, r in scored.items()} == played
    assert scored[CLUB_2].xp_claude == claudes.xp_claude

    await bot.restart()  # nothing is scored or written twice
    await bot.advance(timedelta(hours=2))
    assert await shadow(bot) == scored
