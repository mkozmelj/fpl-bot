"""Ticket 58: the owner's ``/accuracy`` views of the bot's own predictions, and the DM when the
Core model starts or stops beating ``ep_next``.

Most tests store what the jobs would have stored (deadline runs, Footballer stats, Elite figures,
shadow rows) with numbers chosen so every figure can be worked out by hand; the last one gets
there through the jobs.

The default clock is Thursday 19 Nov 2026 18:00 UTC. Footballers: 101 Testkeeper, 102 Fakesson,
103 Placeholder,
201 Gatekeep, 202 Benchwood, 212 Strikewell.
"""

from collections.abc import Mapping
from dataclasses import fields, replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from fplbot.sources.fpl import FplLiveFootballer, FplSource
from fplbot.store.elite import EliteFigures, FootballerShares
from fplbot.store.scout import ScoutShadowRow
from fplbot.store.xp import XpFixtureRow, XpFootballerRow
from tests.advice_world import answer, recorded
from tests.harness import BotHarness

SEASON = "2026-27"
TESTKEEPER, FAKESSON, PLACEHOLDER, GATEKEEP, BENCHWOOD, STRIKEWELL = 101, 102, 103, 201, 202, 212

MENU = (
    "Accuracy views (owner only):\n"
    "/accuracy xp: xP against what was scored\n"
    "/accuracy captain: captain picks and their points\n"
    "/accuracy scout: Scout overrides against actual minutes\n"
    "/accuracy price: the price predictor"
)


async def with_reference(bot: BotHarness, most_captained: Mapping[int, int] | None = None) -> None:
    """The recorded reference data, with FPL's most-captained Footballer by Gameweek."""
    bootstrap = recorded("bootstrap-static")
    for event in bootstrap["events"]:
        event["most_captained"] = (most_captained or {}).get(event["id"])
    bot.fpl.respond("bootstrap-static/", answer(bootstrap))

    async def job(fpl: FplSource) -> None:
        await bot.app.reference.refresh(fpl, max_age=timedelta(0))

    assert await bot.run_job("reference", job)


async def deadline_run(
    bot: BotHarness, gameweek: int, xp: Mapping[int, tuple[float, float, float]]
) -> None:
    """``gameweek``'s deadline run: (Core xP, Baseline xP, ``ep_next``) by Footballer, one
    fixture each."""
    components: dict[str, Any] = dict.fromkeys(
        (
            "appearance",
            "goals",
            "assists",
            "clean_sheet",
            "goals_conceded",
            "saves",
            "bonus",
            "defensive_contribution",
            "cards",
        ),
        0.0,
    )
    await bot.app.xp_store.save(
        SEASON,
        gameweek=gameweek,
        last_gameweek=gameweek,
        trigger="deadline",
        computed_at=bot.clock.now(),
        model_in_use="baseline",
        footballers=[XpFootballerRow(f, 0.0, 0.0, ep) for f, (_, _, ep) in xp.items()],
        fixtures=[
            XpFixtureRow(
                f,
                gameweek * 1000 + f,
                gameweek,
                start_probability=0.9,
                xmins=80.0,
                core_xp=core,
                baseline_xp=baseline,
                **components,
            )
            for f, (core, baseline, _) in xp.items()
        ],
    )


async def played(bot: BotHarness, gameweek: int, points: Mapping[int, int]) -> None:
    """``gameweek``'s stored stats: each Footballer in ``points`` played 90 minutes."""
    blank: dict[str, Any] = dict.fromkeys(f.name for f in fields(FplLiveFootballer))
    await bot.app.footballer_stats_store.save(
        SEASON,
        gameweek,
        [
            FplLiveFootballer(**(blank | {"footballer_id": f, "total_points": p, "minutes": 90}))
            for f, p in points.items()
        ],
    )


async def finished_gw11(bot: BotHarness) -> None:
    """GW11 final: the Core model beat ``ep_next`` on it."""
    await played(bot, 10, {STRIKEWELL: 5, BENCHWOOD: 3, FAKESSON: 4, TESTKEEPER: 2})
    await deadline_run(
        bot,
        11,
        {
            STRIKEWELL: (9.0, 6.0, 12.0),
            BENCHWOOD: (6.0, 5.8, 8.0),
            FAKESSON: (7.0, 3.0, 13.0),
            TESTKEEPER: (3.0, 1.0, 2.0),
            GATEKEEP: (2.0, 0.5, 1.0),  # never plays: not scored
        },
    )
    await played(bot, 11, {STRIKEWELL: 10, BENCHWOOD: 6, FAKESSON: 8, TESTKEEPER: 2})


async def finished_gw12(bot: BotHarness) -> None:
    """GW12 final: the Core model did far worse than ``ep_next`` on it."""
    await deadline_run(
        bot,
        12,
        {
            STRIKEWELL: (2.0, 8.0, 8.0),
            BENCHWOOD: (9.0, 3.0, 3.0),
            FAKESSON: (3.0, 5.0, 5.0),
            TESTKEEPER: (6.0, 1.0, 2.0),
        },
    )
    await played(bot, 12, {STRIKEWELL: 12, BENCHWOOD: 2, FAKESSON: 5, TESTKEEPER: 1})


async def two_finished_gameweeks(bot: BotHarness) -> None:
    await with_reference(bot, {11: TESTKEEPER, 12: STRIKEWELL})
    await finished_gw11(bot)
    await finished_gw12(bot)


async def ask(bot: BotHarness, command: str) -> str:
    before = len(bot.owner.replies)
    await bot.owner.send(command)
    return "\n\n".join(bot.owner.replies[before:])


# --- The command ---------------------------------------------------------------------------


async def test_accuracy_alone_or_with_an_unknown_view_lists_the_four(bot: BotHarness) -> None:
    assert await ask(bot, "/accuracy") == MENU
    assert await ask(bot, "/accuracy everything") == MENU


async def test_no_accuracy_form_answers_anyone_but_the_owner(bot: BotHarness) -> None:
    await two_finished_gameweeks(bot)
    alice = await bot.active_member(user_id=2001, team_id=1001)
    stranger = bot.private_chat(3001)
    said = len(alice.replies)

    for form in ("", " price", " xp", " captain", " scout", " nonsense"):
        await alice.send("/accuracy" + form)
        await stranger.send("/accuracy" + form)

    assert alice.replies[said:] == []
    assert stranger.replies == []


# --- xp ------------------------------------------------------------------------------------


async def test_xp_scores_each_gameweek_and_the_season_for_every_predictor(
    bot: BotHarness,
) -> None:
    await two_finished_gameweeks(bot)

    assert await ask(bot, "/accuracy xp") == (
        "xP accuracy · 2026-27\n"
        "Deadline -90 runs, Footballers who played. Each line: MAE (lower is better) · rank "
        "correlation (higher is better).\n"
        "\n"
        "Season to date · 2 Gameweeks · 8 Footballer-Gameweeks\n"
        "Core  3.38 · 0.10\n"
        "Baseline  1.90 · 0.90\n"
        "ep_next  1.88 · 0.90\n"
        "Last-5 average  2.62 · 1.00\n"
        "Core is not beating ep_next on both.\n"
        "\n"
        "GW12 · 4 Footballers\n"
        "Core  6.00 · -0.80\n"
        "Baseline  1.25 · 1.00\n"
        "ep_next  1.50 · 1.00\n"
        "Last-5 average  2.25 · 1.00\n"
        "\n"
        "GW11 · 4 Footballers\n"
        "Core  0.75 · 1.00\n"
        "Baseline  2.55 · 0.80\n"
        "ep_next  2.25 · 0.80\n"
        "Last-5 average  3.00 · 1.00"
    )


async def test_xp_before_any_deadline_run_gameweek_is_final_says_nothing_is_scored(
    bot: BotHarness,
) -> None:
    await with_reference(bot)
    await played(bot, 10, {STRIKEWELL: 5})  # final, but no deadline run
    await deadline_run(bot, 11, {STRIKEWELL: (9.0, 6.0, 12.0)})  # not final yet

    assert await ask(bot, "/accuracy xp") == (
        "xP accuracy: nothing scored yet. A Gameweek is scored once it is final, if its "
        "deadline -90 xP run was made."
    )


# --- captain -------------------------------------------------------------------------------


async def elite_captains(bot: BotHarness, gameweek: int, shares: Mapping[int, float]) -> None:
    """The top 100k's captain shares as sampled after ``gameweek``'s deadline."""
    figures = EliteFigures(
        cohort="100k",
        gameweek=gameweek,
        cohort_size=100_000,
        target_size=1000,
        sample_size=1000,
        margin_of_error=0.03,
        footballers={f: FootballerShares(0.5, 0.5, share, 0.5) for f, share in shares.items()},
        chips={},
    )
    await bot.app.elite_store.save(SEASON, figures, bot.clock.now())


async def test_captain_shows_each_picks_realised_points(bot: BotHarness) -> None:
    await two_finished_gameweeks(bot)
    # Benchwood is within the tie band of Strikewell on GW11's xP, and captained by more.
    await elite_captains(bot, 10, {BENCHWOOD: 0.4, STRIKEWELL: 0.1})

    assert await ask(bot, "/accuracy captain") == (
        "Captain report · 2026-27\n"
        "Each pick's points in the Gameweek, not doubled. Bot: its Overall rank pick from every "
        "Footballer, ties broken by top 100k captain shares. xP is the deadline -90 run's, "
        "from the model then in use.\n"
        "\n"
        "Season to date · 2 Gameweeks\n"
        "Bot 18 · top xP 22 · FPL most captained 14 · ep_next 20\n"
        "\n"
        "GW12 (Baseline)\n"
        "Bot: Strikewell 12\n"
        "Top xP: Strikewell 12\n"
        "FPL most captained: Strikewell 12\n"
        "ep_next: Strikewell 12\n"
        "\n"
        "GW11 (Baseline)\n"
        "Bot: Benchwood 6\n"
        "Top xP: Strikewell 10\n"
        "FPL most captained: Testkeeper 2\n"
        "ep_next: Fakesson 8"
    )


async def test_captain_leaves_a_gameweek_without_all_four_picks_out_of_the_totals(
    bot: BotHarness,
) -> None:
    await with_reference(bot, {11: TESTKEEPER})  # FPL gives no most-captained for GW12
    await finished_gw11(bot)
    await finished_gw12(bot)

    report = await ask(bot, "/accuracy captain")

    assert "Season to date · 1 Gameweek\nBot 10 · top xP 10 · FPL most captained 2" in report
    assert "FPL most captained: not published" in report


async def test_captain_before_anything_is_scored_says_so(bot: BotHarness) -> None:
    assert await ask(bot, "/accuracy captain") == (
        "Captain report: nothing scored yet. A Gameweek is scored once it is final, if its "
        "deadline -90 xP run was made."
    )


# --- scout ---------------------------------------------------------------------------------

# (minutes, xP) predicted with no overrides, with the regex's, and with Claude's too; then
# what was played and scored.
type Way = tuple[float, float]


def moved(
    gameweek: int, footballer: int, none: Way, regex: Way, claude: Way, actual: tuple[int, int]
) -> ScoutShadowRow:
    return ScoutShadowRow(
        gameweek,
        footballer,
        "baseline",
        xmins_none=none[0],
        xmins_regex=regex[0],
        xmins_claude=claude[0],
        xp_none=none[1],
        xp_regex=regex[1],
        xp_claude=claude[1],
        actual_minutes=actual[0],
        actual_points=actual[1],
    )


async def shadowed(bot: BotHarness, gameweek: int, *rows: ScoutShadowRow) -> None:
    await bot.app.scout_store.replace_shadow(SEASON, gameweek, rows)


async def test_scout_compares_the_three_ways_and_says_the_claude_bar_is_not_met(
    bot: BotHarness,
) -> None:
    await shadowed(
        bot,
        11,
        moved(11, STRIKEWELL, (60, 4.0), (30, 2.0), (30, 2.0), (20, 1)),  # the regex only
        moved(11, BENCHWOOD, (80, 5.0), (80, 5.0), (40, 2.5), (30, 2)),  # Claude only
    )
    await shadowed(bot, 12, moved(12, FAKESSON, (70, 3.0), (70, 3.0), (90, 4.0), (90, 6)))
    unscored = moved(13, TESTKEEPER, (70, 3.0), (10, 1.0), (10, 1.0), (0, 0))
    await shadowed(bot, 13, replace(unscored, actual_minutes=None, actual_points=None))

    assert await ask(bot, "/accuracy scout") == (
        "Scout shadow · 2026-27\n"
        "Final Gameweeks, the Footballers some override moved, against what they played and "
        "scored. MAE, lower is better.\n"
        "\n"
        "All overrides: 3 Footballer-Gameweeks over 2 Gameweeks (moved by the regex: 1, by "
        "Claude: 2)\n"
        "No overrides: minutes 36.7 · xP 3.00\n"
        "Regex: minutes 26.7 · xP 2.33\n"
        "Regex + Claude: minutes 6.7 · xP 1.17\n"
        "\n"
        "Claude-affected: 2 Footballer-Gameweeks over 2 Gameweeks\n"
        "No overrides: minutes 35.0 · xP 3.00\n"
        "Regex: minutes 35.0 · xP 3.00\n"
        "Regex + Claude: minutes 5.0 · xP 1.25\n"
        "\n"
        "Claude bar: NOT met. It takes at least 8 Gameweeks (now 2), at least 30 affected "
        "Footballer-Gameweeks (now 2) and a lower minutes MAE than with no overrides (5.0 "
        "against 35.0).\n"
        "Claude overrides are off."
    )


@pytest.mark.parametrize(
    ("claude_minutes", "bar"),
    [
        (
            40,
            "Claude bar: MET. Over 8 Gameweeks and 32 affected Footballer-Gameweeks its minutes "
            "MAE is 10.0, against 30.0 with no overrides.",
        ),
        (
            90,
            "Claude bar: NOT met. It takes at least 8 Gameweeks (now 8), at least 30 affected "
            "Footballer-Gameweeks (now 32) and a lower minutes MAE than with no overrides (60.0 "
            "against 30.0).",
        ),
    ],
)
async def test_scout_claude_bar_needs_enough_cases_and_a_lower_minutes_error(
    bot: BotHarness, claude_minutes: int, bar: str
) -> None:
    for gameweek in range(4, 12):
        await shadowed(
            bot,
            gameweek,
            *(
                moved(gameweek, f, (60, 3.0), (60, 3.0), (claude_minutes, 2.0), (30, 2))
                for f in (TESTKEEPER, FAKESSON, GATEKEEP, BENCHWOOD)
            ),
        )

    assert f"{bar}\nClaude overrides are off." in await ask(bot, "/accuracy scout")


async def test_scout_before_anything_is_scored_still_says_the_bar_is_not_met(
    bot: BotHarness,
) -> None:
    bot.claude_overrides_live = True
    await bot.restart()

    assert await ask(bot, "/accuracy scout") == (
        "Scout shadow · 2026-27\n"
        "Nothing scored yet: a Gameweek's deadline -90 shadow is scored once it is final.\n"
        "\n"
        "Claude bar: NOT met. It takes at least 8 Gameweeks (now 0), at least 30 affected "
        "Footballer-Gameweeks (now 0) and a lower minutes MAE than with no overrides (n/a "
        "against n/a).\n"
        "Claude overrides are on."
    )


# --- The bar DM ----------------------------------------------------------------------------


def told(bot: BotHarness) -> list[str]:
    return [reply for reply in bot.owner.replies if "ep_next" in reply]


BEATING = (
    "Core now beats ep_next on the season to date (to GW11): MAE 0.75 against 2.25, rank "
    "correlation 1.00 against 0.80. /accuracy xp has the detail."
)
STOPPED = (
    "Core no longer beats ep_next on both on the season to date (to GW12): MAE 3.38 against "
    "1.88, rank correlation 0.10 against 0.90. /accuracy xp has the detail."
)


async def test_the_owner_is_told_once_when_core_starts_and_stops_beating_ep_next(
    bot: BotHarness,
) -> None:
    await finished_gw11(bot)
    await bot.start_scheduling(price_history=False)
    await bot.advance(timedelta(minutes=2))
    await bot.restart()
    await bot.advance(timedelta(hours=2))
    after_gw11 = told(bot)

    await finished_gw12(bot)
    await bot.advance(timedelta(hours=2))
    await bot.restart()
    await bot.advance(timedelta(hours=2))

    assert after_gw11 == [BEATING]
    assert told(bot) == [BEATING, STOPPED]


async def evaluate_bar(bot: BotHarness) -> None:
    assert await bot.run_job("accuracy-bar", bot.app.accuracy_bar.job())


async def test_no_dm_while_core_goes_on_not_beating_ep_next(bot: BotHarness) -> None:
    await finished_gw12(bot)  # on its own: Core is far worse

    await evaluate_bar(bot)

    assert told(bot) == []


async def test_with_core_in_use_the_owner_is_told_if_it_is_not_beating_ep_next_live(
    bot: BotHarness,
) -> None:
    bot.model_in_use = "core"  # switched over, as the backtest met the bar
    await bot.restart()
    await finished_gw12(bot)

    await evaluate_bar(bot)
    await evaluate_bar(bot)

    [message] = told(bot)
    assert message.startswith("Core no longer beats ep_next on both on the season to date")


# --- Through the jobs ----------------------------------------------------------------------


def bootstrap_after(bot: BotHarness, final: int, *, injured: bool) -> None:
    """``bootstrap-static`` with Gameweeks up to ``final`` finished and checked, Fakesson the
    most captained, and Strikewell flagged injured (news the regex reads) or fit."""
    bootstrap = recorded("bootstrap-static")
    for event in bootstrap["events"]:
        if event["id"] <= final:
            event.update(finished=True, data_checked=True, most_captained=FAKESSON)
    if injured:
        [element] = [e for e in bootstrap["elements"] if e["id"] == STRIKEWELL]
        element.update(
            status="i",
            news="Knee injury - Expected back 21 Nov",
            chance_of_playing_this_round=0,
            chance_of_playing_next_round=0,
        )
    bot.fpl.respond("bootstrap-static/", answer(bootstrap))


def live(bot: BotHarness, gameweek: int, points: Mapping[int, int]) -> None:
    """``event/{gameweek}/live/``: only the Footballers in ``points`` played."""
    data = recorded("event/10/live")
    stats = data["elements"][0]["stats"]
    data["elements"] = [
        {"id": f, "stats": {**stats, "minutes": 90, "total_points": p}} for f, p in points.items()
    ]
    bot.fpl.respond(f"event/{gameweek}/live/", answer(data))


async def deadline_job(bot: BotHarness, gameweek: int) -> None:
    async def reference(fpl: FplSource) -> None:
        await bot.app.reference.refresh(fpl, max_age=timedelta(0))

    assert await bot.run_job("reference", reference)
    assert await bot.run_job("footballer-stats", bot.app.footballer_stats.backfill_job())
    assert await bot.run_job("xp", bot.app.xp.before_deadline(gameweek))


async def test_every_view_renders_after_two_gameweeks_run_by_the_jobs(bot: BotHarness) -> None:
    fixtures = recorded("fixtures")
    [gw11] = [f for f in fixtures if f["id"] == 101]
    fixtures.append({**gw11, "id": 111, "event": 12, "kickoff_time": "2026-11-28T12:30:00Z"})
    bot.fpl.respond("fixtures/", answer(fixtures))
    played_points = {STRIKEWELL: 10, BENCHWOOD: 6, PLACEHOLDER: 1}
    bootstrap_after(bot, 10, injured=True)
    bot.clock.move_to(datetime(2026, 11, 21, 9, 30, tzinfo=UTC))
    await deadline_job(bot, 11)
    live(bot, 11, played_points)
    bootstrap_after(bot, 11, injured=False)
    bot.clock.move_to(datetime(2026, 11, 28, 9, 30, tzinfo=UTC))
    await deadline_job(bot, 12)
    live(bot, 12, played_points)
    bootstrap_after(bot, 12, injured=False)
    bot.clock.move_to(datetime(2026, 11, 29, 18, 0, tzinfo=UTC))
    await bot.start_scheduling(price_history=False)
    await bot.advance(timedelta(hours=2))

    xp = await ask(bot, "/accuracy xp")
    captain = await ask(bot, "/accuracy captain")
    scout = await ask(bot, "/accuracy scout")
    price = await ask(bot, "/accuracy price")

    assert "Season to date · 2 Gameweeks · 6 Footballer-Gameweeks" in xp
    # FPL's ep_next: 5.4, 2.0 and 1.2 against 10, 6 and 1 points, both times.
    assert xp.count("ep_next  2.93 · 1.00") == 3
    assert "GW12 (Baseline)" in captain
    assert captain.count("FPL most captained: Fakesson 0") == 2
    assert captain.count("ep_next: Fakesson 0") == 2
    assert "All overrides: 1 Footballer-Gameweek over 1 Gameweek" in scout
    assert "Claude bar: NOT met." in scout
    assert price.startswith("Price predictor accuracy")
