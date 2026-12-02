"""Ticket 58: the owner's ``/accuracy`` views of the bot's own predictions, and the DM when the
Core model starts or stops beating ``ep_next``.

Most tests store what the jobs would have stored (deadline runs, Footballer stats, Elite figures,
shadow rows) with numbers chosen so every figure can be worked out by hand.

The default clock is Thursday 19 Nov 2026 18:00 UTC. Footballers: 101 Testkeeper, 102 Fakesson,
201 Gatekeep, 202 Benchwood, 212 Strikewell.
"""

from collections.abc import Mapping
from dataclasses import fields
from datetime import timedelta
from typing import Any

from fplbot.sources.fpl import FplLiveFootballer, FplSource
from fplbot.store.elite import EliteFigures, FootballerShares
from fplbot.store.xp import XpFixtureRow, XpFootballerRow
from tests.advice_world import answer, recorded
from tests.harness import BotHarness

SEASON = "2026-27"
TESTKEEPER, FAKESSON, GATEKEEP, BENCHWOOD, STRIKEWELL = 101, 102, 201, 202, 212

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
