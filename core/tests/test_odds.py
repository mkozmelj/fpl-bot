"""Ticket 46: the daily football-data.co.uk fetch and the team strengths it feeds.

The odds job (06:00 UK, through the polite client with its own limit) reads the current
season's CSV from the fake football-data transport (``tests/fixtures/football-data``), rates
every club and stores only the derived aggregates: team ratings per run and per-fixture
expected goals. In the recorded CSV Northbridge wins everything and Eastvale Athletic scores
nothing.
"""

from datetime import UTC, datetime, timedelta

from fplbot.jobs.runner import Job
from fplbot.sources.fpl import FplResponse, FplSource
from tests.harness import FOOTBALL_DATA_FIXTURES, BotHarness

SEASON = "2026-27"
CSV_PATH = "mmz4281/2627/E0.csv"
NORTHBRIDGE, SOUTHPORT, EASTVALE = 1, 2, 3
# Fixtures in tests/fixtures/fpl/fixtures.json.
SOUTHPORT_V_EASTVALE = 101  # GW11
NORTHBRIDGE_V_EASTVALE = 150  # not yet scheduled
NORTHBRIDGE_V_SOUTHPORT = 91  # GW10, played

ODDS_DOWN = (
    "ODDS-DOWN: the odds job failed. football-data.co.uk kept failing (429/5xx) after 5 "
    "tries; the last team ratings stay in use."
)
ODDS_RECOVERED = "ODDS-DOWN: the odds job has recovered."

RESULTS_ONLY_CSV = (
    b"Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,FTR\r\n"
    b"E0,22/08/2026,15:00,Southport Rovers,Northbridge,0,2,A\r\n"
    b"E0,19/09/2026,15:00,Eastvale Athletic,Southport Rovers,0,1,A\r\n"
    b"E0,31/10/2026,15:00,Northbridge,Southport Rovers,2,1,H\r\n"
    b"E0,01/11/2026,16:30,Eastvale Athletic,Northbridge,0,3,A\r\n"
)


def reference_job(bot: BotHarness) -> Job:
    async def job(fpl: FplSource) -> None:
        await bot.app.reference.refresh(fpl)

    return job


async def with_reference(bot: BotHarness) -> None:
    assert await bot.run_job("reference", reference_job(bot))


async def expected_goals(bot: BotHarness) -> dict[int, tuple[float, float]]:
    return await bot.app.team_strength.fixture_expected_goals(SEASON)


def odds_told(bot: BotHarness) -> list[str]:
    return [reply for reply in bot.owner.replies if "odds job" in reply]


async def test_the_odds_job_rates_every_fixture_from_the_csv(bot: BotHarness) -> None:
    await with_reference(bot)

    assert await bot.run_job("odds", bot.app.odds.job())

    goals = await expected_goals(bot)
    assert set(goals) == {91, 92, SOUTHPORT_V_EASTVALE, NORTHBRIDGE_V_EASTVALE}
    northbridge, eastvale = goals[NORTHBRIDGE_V_EASTVALE]
    southport, eastvale_away = goals[SOUTHPORT_V_EASTVALE]
    assert northbridge > southport > eastvale_away
    assert northbridge > eastvale
    assert [r.path for r in bot.football_data.requests] == [CSV_PATH]
    assert bot.owner.replies == []


async def test_the_fetch_is_polite_and_made_once_a_day(bot: BotHarness) -> None:
    await with_reference(bot)

    await bot.run_job("odds", bot.app.odds.job())
    await bot.run_job("odds", bot.app.odds.job())  # the same UK day: done already

    (request,) = bot.football_data.requests
    assert request.headers["User-Agent"].startswith("Mozilla/5.0")
    assert not any(r.path.startswith("mmz") for r in bot.fpl.requests)


async def test_a_file_without_match_xg_or_odds_falls_back_to_results(bot: BotHarness) -> None:
    await with_reference(bot)
    bot.football_data.respond(CSV_PATH, FplResponse(200, RESULTS_ONLY_CSV))

    assert await bot.run_job("odds", bot.app.odds.job())

    goals = await expected_goals(bot)
    northbridge, eastvale = goals[NORTHBRIDGE_V_EASTVALE]
    assert northbridge > eastvale


async def test_no_raw_csv_value_is_stored(bot: BotHarness) -> None:
    await with_reference(bot)

    await bot.run_job("odds", bot.app.odds.job())

    stored = await bot.database_text()
    assert "Whistlecombe" not in stored  # the referee column
    assert "Westmoor" not in stored  # a club FPL doesn't know: skipped
    assert "4.83" not in stored  # a closing price
    assert "fixture_expected_goals" in stored


async def test_source_down_keeps_the_last_ratings_and_tells_the_owner_after_two_days(
    bot: BotHarness,
) -> None:
    await with_reference(bot)
    await bot.run_job("odds", bot.app.odds.job())  # Thu
    rated_thursday = await expected_goals(bot)

    bot.football_data.respond(CSV_PATH, FplResponse(503))
    await each_morning(bot, datetime(2026, 11, 20, 6, 0, tzinfo=UTC))  # Fri: down
    told_after_one_day = odds_told(bot)
    await each_morning(bot, datetime(2026, 11, 21, 6, 0, tzinfo=UTC))  # Sat: down
    told_after_two_days = odds_told(bot)
    ratings_while_down = await expected_goals(bot)

    bot.football_data.respond(CSV_PATH, fixture_csv())
    await each_morning(bot, datetime(2026, 11, 22, 6, 0, tzinfo=UTC))  # Sun: back

    assert told_after_one_day == []
    assert told_after_two_days == [ODDS_DOWN]
    assert ratings_while_down == rated_thursday
    assert odds_told(bot) == [ODDS_DOWN, ODDS_RECOVERED]


async def test_the_fetch_runs_at_06_00_uk_and_a_restart_the_same_day_does_not_repeat_it(
    bot: BotHarness,
) -> None:
    await with_reference(bot)
    await bot.start_scheduling(price_history=False)  # Thu 18:00: the day's run, caught up
    caught_up = fetch_times(bot)

    await bot.advance(datetime(2026, 11, 20, 6, 30, tzinfo=UTC) - bot.clock.now())
    await bot.restart()
    await bot.advance(timedelta(hours=1))

    assert caught_up == ["19 Nov 18:00"]
    assert fetch_times(bot) == ["19 Nov 18:00", "20 Nov 06:00"]


def fetch_times(bot: BotHarness) -> list[str]:
    return [f"{r.at:%d %b %H:%M}" for r in bot.football_data.requests]


async def each_morning(bot: BotHarness, at: datetime) -> None:
    """Move to ``at`` and run the odds job, as its 06:00 UK run does."""
    await bot.advance(at - bot.clock.now())
    await bot.run_job("odds", bot.app.odds.job())


def fixture_csv() -> FplResponse:
    return FplResponse(200, (FOOTBALL_DATA_FIXTURES / CSV_PATH).read_bytes())
