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
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any

from fplbot.sources.fpl import FplFootballer, FplResponse, FplSource, Priority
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


# --- Prior-season totals (element-summary history_past) -------------------------------------
# Fixtures: Fakesson (102, code 90102) has 2024/25 and 2025/26 rows; Strikewell (212) only a
# 2023/24 one; every other Footballer answers 404 (no such summary).

FOOTBALLERS = (101, 102, 103, *range(201, 214))


def summaries_requested(bot: BotHarness) -> list[str]:
    return [r.path for r in bot.fpl.requests if r.path.startswith("element-summary/")]


async def with_priors(bot: BotHarness) -> None:
    await bot.start_scheduling(price_history=False, priors=True)
    await bot.advance(timedelta(minutes=5))


async def test_last_seasons_totals_are_read_once_a_season_and_kept_by_code(
    bot: BotHarness,
) -> None:
    await with_priors(bot)
    await bot.restart()
    await bot.advance(timedelta(hours=2))

    assert summaries_requested(bot) == [f"element-summary/{f}" for f in FOOTBALLERS]
    stored = await bot.database_text()
    # season, code, prior season, points, minutes, starts, goals, assists, clean sheets,
    # conceded, saves, bonus, bps, xG, xA, xGC, defensive contribution, yellow, red, own
    # goals, penalties missed, penalties saved, then when it was read.
    assert row_of(stored, "footballer_priors", "('2026-27', 90102,").startswith(
        "footballer_priors: ('2026-27', 90102, '2025-26', 188, 3012, 34, 13, 10, 11, 35, 0, "
        "21, 588, 12.07, 8.64, 33.48, 236, 6, 1, 1, 0, 0, "
    )
    # No 2025/26 row (Strikewell), or no summary at all: asked once, nothing known.
    for code in (90212, 90101):
        assert row_of(stored, "footballer_priors", f"('2026-27', {code},").startswith(
            f"footballer_priors: ('2026-27', {code}, None, None, None, "
        )
    assert "job_completions: ('2026-27', 'priors', '2025-26'," in stored
    # Only the previous season's totals: no other season's points, no cost or ICT figure.
    priors_text = "\n".join(rows(stored, "footballer_priors"))
    for other in (", 173, ", ", 207, ", "744.2", "1004.0", "2023-24", "2024-25"):
        assert other not in priors_text
    assert "744.2" not in stored
    priors = await bot.app.priors_store.by_footballer("2026-27")
    assert list(priors) == [102]  # keyed by this season's Footballer ID, for the xP job
    assert (priors[102].minutes, priors[102].expected_goals) == (3012, 12.07)


async def test_a_partial_read_resumes_where_it_stopped(bot: BotHarness) -> None:
    bot.fpl.respond("element-summary/203/", FplResponse(403, b"Forbidden"))
    await with_priors(bot)
    stopped_at = summaries_requested(bot)

    bot.fpl.respond("element-summary/203/", FplResponse(404, b"{}"))
    await bot.restart()  # startup catch-up
    await bot.advance(timedelta(minutes=5))

    assert stopped_at == [f"element-summary/{f}" for f in (101, 102, 103, 201, 202, 203)]
    assert summaries_requested(bot)[len(stopped_at) :] == [
        f"element-summary/{f}" for f in range(203, 214)
    ]
    assert "job_completions: ('2026-27', 'priors', '2025-26'," in await bot.database_text()


async def test_reading_priors_never_delays_an_interactive_command_or_the_price_alert(
    bot: BotHarness,
) -> None:
    def fetch(path: str) -> Callable[[FplSource], Awaitable[None]]:
        async def job(fpl: FplSource) -> None:
            await fpl.get_json(path)

        return job

    await bot.run_job("reference", lambda fpl: bot.app.reference.refresh(fpl))
    await bot.advance(timedelta(seconds=5))
    before = len(bot.fpl.requests)
    bot.start_job("priors", bot.app.priors.job(), Priority.ELITE)
    await bot.advance(timedelta(seconds=2.5))  # summaries went out at 0, 1 and 2 s

    bot.start_job("lookup", fetch("entry/999/"), Priority.INTERACTIVE)
    bot.start_job("price-alert", fetch("bootstrap-static/"), Priority.PRICE_ALERT)
    await bot.advance(timedelta(minutes=1))

    paths = bot.fpl.requested_paths[before:]
    assert paths[3:5] == ["entry/999", "bootstrap-static"]  # the next two free slots
    assert len(summaries_requested(bot)) == len(FOOTBALLERS)
