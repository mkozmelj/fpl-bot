"""Ticket 49: the xP job, what it stores and when it runs.

The default clock is Thursday 19 Nov 2026 18:00 UTC: GW10 is the last deadline (final), GW11 the
next (Sat 21 Nov 11:00 UTC, so its deadline -90 run is due 09:30) and GW12 the one after (Sat 28
Nov 11:00). Europe/London is UTC then, so the morning run is due 06:30 UTC. The fixtures give
GW11 one match, club 2 v club 3; Footballer 101 (club 1) blanks it, 212 (club 3) plays.
"""

from datetime import UTC, date, datetime, timedelta

import pytest

from fplbot.jobs.runner import Job
from fplbot.sources.fpl import FplResponse, FplSource
from fplbot.store.xp import XpRunInfo
from tests.harness import FOOTBALL_DATA_FIXTURES, BotHarness, canned_fpl_response, fpl_fixture

SEASON = "2026-27"
SETTLE = timedelta(minutes=2)
CSV_PATH = "mmz4281/2627/E0.csv"
FOOTBALLERS = 16
BLANKS_GW11, PLAYS_GW11 = 101, 212
GW11_DEADLINE = datetime(2026, 11, 21, 11, 0, tzinfo=UTC)
XP_FAILED = "FPL-BAD-DATA: the xp job failed. FPL answered without the fields we need."
XP_RECOVERED = "FPL-BAD-DATA: the xp job has recovered."


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 11, day, hour, minute, tzinfo=UTC)


async def scheduled(bot: BotHarness) -> None:
    """Production startup's scheduled work with the xP job on."""
    await bot.start_scheduling(price_history=False, xp=True)
    await bot.advance(SETTLE)


async def advance_to(bot: BotHarness, moment: datetime) -> None:
    await bot.advance(moment - bot.clock.now())


async def stored_runs(bot: BotHarness) -> list[XpRunInfo]:
    return await bot.app.xp_store.runs(SEASON)


async def runs(bot: BotHarness) -> list[tuple[str, int]]:
    """(trigger, Gameweek predicted) of every stored xP run, oldest first."""
    return [(r.trigger, r.gameweek) for r in await stored_runs(bot)]


async def kept(bot: BotHarness) -> list[tuple[str, str]]:
    return [(r.trigger, f"{r.computed_at:%d %H:%M}") for r in await stored_runs(bot)]


async def made_at(bot: BotHarness, trigger: str) -> list[str]:
    return [f"{r.computed_at:%d %H:%M}" for r in await stored_runs(bot) if r.trigger == trigger]


async def down_until(bot: BotHarness, moment: datetime) -> None:
    """The process is down until ``moment``, then starts again (which skips simulating the
    hours in between, and so keeps these tests quick)."""
    bot.clock.move_to(moment)
    await bot.restart()
    await bot.advance(SETTLE)


async def with_reference(bot: BotHarness) -> None:
    async def job(fpl: FplSource) -> None:
        await bot.app.reference.refresh(fpl)

    assert await bot.run_job("reference", job)


async def xp_run(bot: BotHarness, job: Job) -> bool:
    return await bot.run_job("xp", job)


def table_rows(stored: str, table: str) -> list[str]:
    return [line for line in stored.splitlines() if line.startswith(f"{table}: ")]


def xp_told(bot: BotHarness) -> list[str]:
    return [reply for reply in bot.owner.replies if "the xp job" in reply]


# --- Triggers ------------------------------------------------------------------------------


async def test_startup_catches_up_the_morning_run_and_the_one_after_gw_final(
    bot: BotHarness,
) -> None:
    await scheduled(bot)

    stored = await stored_runs(bot)
    assert sorted(r.trigger for r in stored) == ["final", "morning"]
    assert [r.gameweek for r in stored] == [11, 11]
    assert [r.current for r in stored] == [False, True]
    assert await bot.app.completions.done_periods("xp", SEASON, ["2026-11-19", "final-gw10"]) == {
        "2026-11-19",
        "final-gw10",
    }
    assert bot.owner.replies == []


async def test_each_trigger_runs_once_and_writes_one_run(bot: BotHarness) -> None:
    await scheduled(bot)
    await down_until(bot, at(21, 9, 20))  # Saturday's morning run, caught up
    await advance_to(bot, at(21, 9, 40))  # the deadline -90 run
    await bot.restart()  # a restart repeats nothing
    await bot.advance(SETTLE)
    after_deadline_run = await kept(bot)

    # Running a finished trigger again changes nothing.
    for job in (
        bot.app.xp.morning(date(2026, 11, 21)),
        bot.app.xp.after_final(10),
        bot.app.xp.before_deadline(11),
    ):
        assert await xp_run(bot, job)

    # The latest two runs: the others are pruned.
    assert after_deadline_run == [("morning", "21 09:20"), ("deadline", "21 09:30")]
    assert await kept(bot) == after_deadline_run


async def test_the_morning_run_is_at_06_30_uk(bot: BotHarness) -> None:
    await scheduled(bot)
    await down_until(bot, at(20, 6, 20))
    before = await made_at(bot, "morning")

    await advance_to(bot, at(20, 6, 31))

    assert before == ["19 18:00"]
    # Only the last 2 runs are kept: Thursday's morning run has been pruned.
    assert await made_at(bot, "morning") == ["20 06:30"]


async def test_a_restart_after_a_missed_morning_run_catches_it_up(bot: BotHarness) -> None:
    await scheduled(bot)

    await down_until(bot, at(20, 9, 0))  # down at 06:30

    assert await made_at(bot, "morning") == ["20 09:00"]
    assert await bot.app.completions.done("xp", SEASON, "2026-11-20")


async def test_a_missed_deadline_run_is_redone_before_the_deadline(bot: BotHarness) -> None:
    await scheduled(bot)

    await down_until(bot, at(21, 10, 15))  # down at 09:30

    assert await made_at(bot, "deadline") == ["21 10:15"]


async def test_a_deadline_run_missed_past_the_deadline_is_skipped(bot: BotHarness) -> None:
    await scheduled(bot)

    await down_until(bot, GW11_DEADLINE + timedelta(minutes=30))
    assert await xp_run(bot, bot.app.xp.before_deadline(11))  # even run by hand: too late

    assert await made_at(bot, "deadline") == []
    assert not await bot.app.completions.done("xp", SEASON, "deadline-gw11")


async def test_the_morning_run_waits_for_the_odds_fetch_still_running(bot: BotHarness) -> None:
    csv = (FOOTBALL_DATA_FIXTURES / CSV_PATH).read_bytes()
    bot.football_data.respond(CSV_PATH, FplResponse(503), FplResponse(200, csv))

    await scheduled(bot)

    rated_at = bot.football_data.requests[-1].at
    [morning] = [r for r in await stored_runs(bot) if r.trigger == "morning"]
    assert len(bot.football_data.requests) == 2
    assert morning.computed_at >= rated_at > at(19, 18, 0)


# --- What a run stores ---------------------------------------------------------------------


async def test_advice_reads_the_current_run_with_the_model_in_use(bot: BotHarness) -> None:
    assert await bot.app.xp_reader.current(SEASON) is None

    await scheduled(bot)

    current = await bot.app.xp_reader.current(SEASON)
    assert current is not None
    assert current.model == "baseline"  # as shipped
    assert current.table.gameweeks == (11, 12)
    assert current.covers(11)
    assert not current.covers(13)
    xp = current.xp_in(11)
    assert len(xp) == FOOTBALLERS
    assert xp[BLANKS_GW11] == 0
    assert xp[PLAYS_GW11] > 0
    [fixture] = current.table.fixtures_of(PLAYS_GW11)
    assert fixture.components is None
    assert 0 < fixture.start_probability <= 1
    assert current.table.decayed[PLAYS_GW11] > 0

    # Both models are stored, whichever is in use.
    core = await bot.app.xp_reader.table(current.run, "core")
    [core_fixture] = core.fixtures_of(PLAYS_GW11)
    assert core_fixture.components is not None
    assert abs(core_fixture.components.total - core_fixture.xp) < 1e-4
    assert core_fixture.start_probability == fixture.start_probability

    bot.model_in_use = "core"
    await bot.restart()
    switched = await bot.app.xp_reader.current(SEASON)
    assert switched is not None
    assert switched.model == "core"
    assert switched.xp_in(11) == {f: core.gameweek(f, 11).xp for f in xp}


async def stored_ep_next(bot: BotHarness) -> dict[int, float]:
    """Every ``ep_next`` kept with a stored run, by Footballer."""
    return {
        row.footballer_id: row.ep_next
        for run in await bot.app.xp_store.runs(SEASON)
        for row in await bot.app.xp_store.footballers(run.id)
        if row.ep_next is not None
    }


async def test_only_the_deadline_run_stores_ep_next(bot: BotHarness) -> None:
    await scheduled(bot)
    await down_until(bot, at(21, 9, 20))
    before = await stored_ep_next(bot)

    await advance_to(bot, at(21, 9, 32))

    stored = await stored_ep_next(bot)
    [deadline_run] = [r for r in await bot.app.xp_store.runs(SEASON) if r.trigger == "deadline"]
    assert before == {}
    assert len(stored) == FOOTBALLERS
    assert stored[101] == pytest.approx(3.5)
    assert stored[102] == pytest.approx(6.1)
    assert stored[212] == pytest.approx(5.4)
    assert deadline_run.current


async def test_pruning_keeps_the_last_two_runs_and_every_deadline_run(bot: BotHarness) -> None:
    await with_reference(bot)

    async def run_at(moment: datetime, job: Job) -> None:
        bot.clock.move_to(moment)
        assert await xp_run(bot, job)

    def morning(day: int) -> Job:
        return bot.app.xp.morning(date(2026, 11, day))

    await run_at(at(19, 18), morning(19))
    await run_at(at(19, 19), bot.app.xp.after_final(10))
    await run_at(at(21, 9, 30), bot.app.xp.before_deadline(11))
    for day in (22, 23, 24):
        await run_at(at(day, 6, 30), morning(day))
    after_gw11 = await kept(bot)
    await run_at(at(28, 6, 30), morning(28))
    await run_at(at(28, 9, 30), bot.app.xp.before_deadline(12))

    assert after_gw11 == [
        ("deadline", "21 09:30"),
        ("morning", "23 06:30"),
        ("morning", "24 06:30"),
    ]
    assert await kept(bot) == [
        ("deadline", "21 09:30"),
        ("morning", "28 06:30"),
        ("deadline", "28 09:30"),
    ]
    assert [r.current for r in await stored_runs(bot)] == [False, False, True]

    # Storage stays small: one row per kept run and Footballer, one per Footballer and fixture,
    # and nothing left of pruned runs. A season keeps at most 40 runs (38 deadlines and 2).
    stored = await bot.database_text()
    fixture_rows = [len(await bot.app.xp_store.fixtures(r.id)) for r in await stored_runs(bot)]
    assert len(table_rows(stored, "xp_runs")) == 3
    assert len(table_rows(stored, "xp_footballers")) == 3 * FOOTBALLERS
    # Only GW11's match is ever in a horizon: the 10 Footballers of clubs 2 and 3.
    assert fixture_rows == [10, 0, 0]
    assert len(table_rows(stored, "xp_fixtures")) == 10


# --- Failure and /status -------------------------------------------------------------------


async def test_a_failing_run_tells_the_owner_once_and_leaves_the_previous_run_current(
    bot: BotHarness,
) -> None:
    await with_reference(bot)
    assert await xp_run(bot, bot.app.xp.morning(date(2026, 11, 19)))
    previous = await bot.app.xp_reader.current(SEASON)
    bot.fpl.respond("bootstrap-static/", canned_fpl_response("bootstrap-static-missing-fields"))
    await bot.advance(timedelta(minutes=20))  # the bootstrap-static in memory is stale

    assert not await xp_run(bot, bot.app.xp.morning(date(2026, 11, 20)))
    told_at_first_failure = xp_told(bot)
    assert not await xp_run(bot, bot.app.xp.after_final(10))

    assert told_at_first_failure == [XP_FAILED]
    assert xp_told(bot) == [XP_FAILED]
    assert await bot.app.xp_reader.current(SEASON) == previous
    assert not await bot.app.completions.done("xp", SEASON, "2026-11-20")


async def test_the_owner_hears_when_the_xp_job_recovers(bot: BotHarness) -> None:
    await with_reference(bot)
    bot.fpl.respond("bootstrap-static/", canned_fpl_response("bootstrap-static-missing-fields"))
    await bot.advance(timedelta(minutes=20))
    assert not await xp_run(bot, bot.app.xp.morning(date(2026, 11, 19)))

    bot.fpl.respond("bootstrap-static/", fpl_fixture("bootstrap-static/"))
    assert await xp_run(bot, bot.app.xp.morning(date(2026, 11, 19)))

    assert xp_told(bot) == [XP_FAILED, XP_RECOVERED]


async def test_status_shows_the_last_xp_run_the_model_and_the_next_runs(
    bot: BotHarness,
) -> None:
    await bot.owner.send("/status")
    empty = bot.owner.last_reply.splitlines()[-3:-1]  # the Claude line is last
    await scheduled(bot)

    await bot.owner.send("/status")

    assert empty == [
        "xP: never run · model in use: Baseline",
        "Next xP runs: none scheduled",
    ]
    assert bot.owner.last_reply.splitlines()[-3:-1] == [
        "xP: last run 19 Nov 18:00 UTC (after GW final, from GW11) · model in use: Baseline",
        "Next xP runs: 20 Nov 06:30 UTC (morning), 21 Nov 09:30 UTC (deadline −90, GW11), "
        "and after each GW is final",
    ]
