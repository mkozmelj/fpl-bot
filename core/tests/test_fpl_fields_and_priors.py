"""Ticket 45: the FPL data the xP model needs that Phase 1 did not keep.

- ``event/{gw}/live`` rows gain defensive contribution, cards, own goals and penalties; the
  launch backfill re-reads Gameweeks stored before them once.
- ``footballers`` gains FPL's stable ``code``; the news log gains ``chance_of_playing_*``.
- ``bootstrap-static``'s ``ep_next``, chances and set-piece order reach jobs (in memory only).
- Prior-season totals: ``element-summary/{id}`` ``history_past``, once a season, at the lowest
  priority, keyed by ``code``.

The default clock is Thursday 19 Nov 2026 18:00 UTC (season 2026-27, GW1-10 final). The shared
fixtures give every Footballer the code 90000 + id; ``element-summary`` answers are built here.
"""

import json
from datetime import timedelta
from typing import Any

from fplbot.sources.fpl import FplFootballer, FplResponse, FplSource
from tests.harness import BotHarness, fpl_fixture

SETTLE = timedelta(minutes=2)


def rows(stored: str, table: str) -> list[str]:
    return [line for line in stored.splitlines() if line.startswith(f"{table}: ")]


def row_of(stored: str, table: str, prefix: str) -> str:
    [row] = [line for line in rows(stored, table) if line.startswith(f"{table}: {prefix}")]
    return row


def json_response(data: Any) -> FplResponse:
    return FplResponse(200, json.dumps(data).encode(), {"content-type": "application/json"})


def live_without_new_fields(gameweek: int) -> FplResponse:
    """A recorded ``event/{gw}/live`` as an older season gave it: no defensive contribution,
    cards, own goals or penalties."""
    data = json.loads(fpl_fixture(f"event/{gameweek}/live/").body)
    for element in data["elements"]:
        for key in (
            "defensive_contribution",
            "yellow_cards",
            "red_cards",
            "own_goals",
            "penalties_missed",
            "penalties_saved",
        ):
            element["stats"].pop(key, None)
    return json_response(data)


async def scheduled(bot: BotHarness) -> None:
    """Production startup's scheduled work (catch-up and launch backfills)."""
    await bot.start_scheduling(price_history=False)
    await bot.advance(SETTLE)


# --- Per-Gameweek stats --------------------------------------------------------------------


async def test_gameweek_stats_keep_defensive_contribution_cards_and_penalties(
    bot: BotHarness,
) -> None:
    bot.fpl.respond("event/9/live/", live_without_new_fields(9))

    await scheduled(bot)

    stored = await bot.database_text()
    # defensive_contribution, yellow_cards, red_cards, own_goals, penalties_missed,
    # penalties_saved: the recorded GW10 has them (Testkeeper: 5 CBIT actions, nothing else).
    assert row_of(stored, "footballer_gameweek_stats", "('2026-27', 10, 101,").endswith(
        ", 5, 0, 0, 0, 0, 0)"
    )
    # FPL left them out for GW9: NULL, never 0.
    assert row_of(stored, "footballer_gameweek_stats", "('2026-27', 9, 101,").endswith(
        ", None, None, None, None, None, None)"
    )


async def test_the_launch_backfill_rereads_gameweeks_stored_before_the_new_fields_once(
    bot: BotHarness,
) -> None:
    for gameweek in range(1, 11):  # Phase 1 read every final Gameweek already
        await bot.app.completions.record("gw_stats", "2026-27", f"gw{gameweek}", bot.clock.now())

    await scheduled(bot)
    await bot.restart()
    await bot.advance(SETTLE)

    live = sorted(r.path for r in bot.fpl.requests if r.path.endswith("/live"))
    assert live == sorted(f"event/{gw}/live" for gw in range(1, 11))
    stored = await bot.database_text()
    assert row_of(stored, "footballer_gameweek_stats", "('2026-27', 10, 101,").endswith(
        ", 5, 0, 0, 0, 0, 0)"
    )


# --- bootstrap-static: code, chances, ep_next and set-piece order ---------------------------


def bootstrap(**changes: dict[str, Any]) -> FplResponse:
    """The shared ``bootstrap-static`` with some Footballers' fields changed (``f212={...}``:
    Footballer 212's fields; a value of ``...`` removes the field, as FPL omitting it)."""
    data = json.loads(fpl_fixture("bootstrap-static/").body)
    for element in data["elements"]:
        for key, value in changes.get(f"f{element['id']}", {}).items():
            if value is ...:
                element.pop(key, None)
            else:
                element[key] = value
    return json_response(data)


async def test_footballers_keep_fpls_stable_code(bot: BotHarness) -> None:
    bot.fpl.respond("bootstrap-static/", bootstrap(f213={"code": ...}))

    await scheduled(bot)

    stored = await bot.database_text()
    assert row_of(stored, "footballers", "('2026-27', 102,").endswith(", 90102)")
    assert row_of(stored, "footballers", "('2026-27', 213,").endswith(", None)")


async def test_jobs_see_ep_next_chances_and_set_piece_order(bot: BotHarness) -> None:
    bot.fpl.respond("bootstrap-static/", bootstrap(f212={"ep_next": ..., "status": ...}))
    seen: list[FplFootballer] = []

    async def xp_job(fpl: FplSource) -> None:
        seen.extend((await fpl.reference()).footballers)

    await bot.run_job("xp", xp_job)
    await bot.run_job("reference", lambda fpl: bot.app.reference.refresh(fpl))

    by_id = {footballer.id: footballer for footballer in seen}
    fakesson, placeholder, strikewell = by_id[102], by_id[103], by_id[212]
    assert (fakesson.code, fakesson.status, fakesson.ep_next) == (90102, "a", 6.1)
    assert fakesson.chance_of_playing_this_round is None
    assert fakesson.chance_of_playing_next_round is None
    assert (
        fakesson.penalties_order,
        fakesson.direct_freekicks_order,
        fakesson.corners_and_indirect_freekicks_order,
    ) == (1, 1, 2)
    assert (placeholder.status, placeholder.chance_of_playing_this_round) == ("d", 75)
    assert placeholder.chance_of_playing_next_round == 75
    assert (strikewell.ep_next, strikewell.status) == (None, "a")  # FPL left them out
    assert "6.1" not in await bot.database_text()  # held in memory only, never stored


# --- The news log ---------------------------------------------------------------------------


async def test_a_news_row_is_written_when_only_the_chance_of_playing_changes(
    bot: BotHarness,
) -> None:
    await bot.start_scheduling()  # with the hourly news reads
    await bot.advance(timedelta(minutes=30))
    first_read = rows(await bot.database_text(), "footballer_news")

    bot.fpl.respond(
        "bootstrap-static/",
        bootstrap(f103={"chance_of_playing_next_round": 50}),  # status and news unchanged
    )
    await bot.advance(timedelta(hours=1))
    later = rows(await bot.database_text(), "footballer_news")

    assert len(first_read) == 16  # the first read records everyone once
    [placeholder] = [r for r in first_read if ", 103, " in r]
    assert placeholder.endswith(", 'd', '', 75, 75)")  # this round, next round
    [change] = later[16:]
    assert ", 103, " in change
    assert change.endswith(", 'd', '', 75, 50)")
