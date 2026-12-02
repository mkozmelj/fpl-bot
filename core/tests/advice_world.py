"""A small, fully controlled world for the advice commands (tickets 51 on): chosen next-Gameweek
xP, fixtures and doubts, reached only through FPL answers and the bot's own jobs.

How the numbers come out (Baseline, the model in use): every Footballer started all of GW6-10
and scored nothing, so his GW11 xP is half of ``ep_next`` (scripted as twice the wanted xP),
split over his club's fixtures and summed again, and he starts each fixture with probability
0.89. A doubtful Footballer (FPL: 75%) keeps the same xP but starts with 0.66, below the
vice-captain floor.

The clock is the harness default (Thu 19 Nov 2026 18:00 UTC): GW10 is the last deadline, GW11
the next. Clubs: 1 Testkeeper 101, Fakesson 102, Backline 203, Sparesby 207, Crossley 210,
Lastpick 213; 2 Placeholder 103, Benchwood 202, Wallace 204, Passmore 208, Reservo 211;
3 Gatekeep 201, Blockley 205, Tackleton 206, Dribbleton 209, Strikewell 212. Clubs 4 to 6 are
only opponents. Team 1001's GW10 XI is 201, 203-206, 102 (captain), 208-210, 103, 212; its
bench 202, 207, 211, 213.
"""

import json
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta
from typing import Any

from fplbot.sources.fpl import FplResponse, FplSource
from tests.harness import FPL_FIXTURES, BotHarness, Chat
from tests.test_league import member_with_goal

GW11_SATURDAY = "2026-11-21T12:30:00Z"
# More than the congestion window after Saturday, so it doesn't lower the start probability.
GW11_THURSDAY = "2026-11-26T20:00:00Z"
# Clubs 2 v 3 and 1 v 4: one match each, in two different matches.
TWO_MATCHES = ((2, 3, GW11_SATURDAY), (1, 4, GW11_SATURDAY))


def recorded(name: str) -> Any:
    """The recorded FPL fixture ``name``, as data to adapt."""
    return json.loads((FPL_FIXTURES / f"{name}.json").read_text())


def answer(data: Any) -> FplResponse:
    return FplResponse(200, json.dumps(data).encode(), {"content-type": "application/json"})


def script_world(
    bot: BotHarness,
    xp: Mapping[int, float],
    *,
    matches: Sequence[tuple[int, int, str]] = TWO_MATCHES,
    doubtful: Sequence[int] = (),
    clubs: Mapping[int, int] | None = None,
    last_gameweek: int | None = None,
    chances: Mapping[int, int] | None = None,
) -> None:
    """``xp``: wanted GW11 xP by Footballer (others 0). ``matches``: GW11's (home club, away
    club, kickoff). ``clubs``: Footballers moved to another club. ``chances``: FPL's chance of
    playing of other doubtful Footballers (``doubtful`` ones have 75%). ``last_gameweek``:
    lengthen the recorded season (which ends at GW12) to this Gameweek."""
    chances = {**dict.fromkeys(doubtful, 75), **(chances or {})}
    bootstrap = recorded("bootstrap-static")
    final = bootstrap["events"][-1]
    start = datetime.fromisoformat(final["deadline_time"])
    for number in range(final["id"] + 1, (last_gameweek or 0) + 1):
        deadline = start + timedelta(weeks=number - final["id"])
        bootstrap["events"].append(
            {**final, "id": number, "deadline_time": deadline.strftime("%Y-%m-%dT%H:%M:%SZ")}
        )
    club = bootstrap["teams"][0]
    bootstrap["teams"] += [
        {**club, "id": number, "name": f"Opponent {number}", "short_name": f"OP{number}"}
        for number in (4, 5, 6)
    ]
    for element in bootstrap["elements"]:
        element["team"] = (clubs or {}).get(element["id"], element["team"])
        chance = chances.get(element["id"])
        element["status"] = "a" if chance is None else "d"
        element["news"] = ""
        element["chance_of_playing_this_round"] = chance
        element["chance_of_playing_next_round"] = chance
        element["ep_next"] = f"{2 * xp.get(element['id'], 0.0):.1f}"
    bot.fpl.respond("bootstrap-static/", answer(bootstrap))

    # No played fixtures: with them, a club's two GW10 matches would lower its start rates.
    unplayed = recorded("fixtures")[-1]
    fixtures = [unplayed]
    fixtures += [
        {**unplayed, "id": 300 + i, "event": 11, "kickoff_time": at, "team_h": h, "team_a": a}
        for i, (h, a, at) in enumerate(matches)
    ]
    bot.fpl.respond("fixtures/", answer(fixtures))

    stats = recorded("event/10/live")["elements"][0]["stats"]
    started = {"minutes": 90, "starts": 1, "total_points": 0}
    everyone = {
        "elements": [{"id": e["id"], "stats": {**stats, **started}} for e in bootstrap["elements"]]
    }
    for gameweek in range(6, 11):
        bot.fpl.respond(f"event/{gameweek}/live/", answer(everyone))


async def run_xp(bot: BotHarness) -> None:
    """A reference refresh, the Footballer-stats backfill and an xP run, as the jobs would."""

    async def reference(fpl: FplSource) -> None:
        await bot.app.reference.refresh(fpl)

    assert await bot.run_job("reference", reference)
    assert await bot.run_job("footballer-stats", bot.app.footballer_stats.backfill_job())
    assert await bot.run_job("xp", bot.app.xp.morning(date(2026, 11, 19)))


async def advised_member(
    bot: BotHarness,
    xp: Mapping[int, float],
    *,
    matches: Sequence[tuple[int, int, str]] = TWO_MATCHES,
    doubtful: Sequence[int] = (),
    clubs: Mapping[int, int] | None = None,
    chances: Mapping[int, int] | None = None,
    league: str | None = None,
    last_gameweek: int | None = None,
) -> Chat:
    """Team 1001's Member in this world, with the Squad backfilled and an xP run stored."""
    script_world(
        bot,
        xp,
        matches=matches,
        doubtful=doubtful,
        clubs=clubs,
        chances=chances,
        last_gameweek=last_gameweek,
    )
    member = await member_with_goal(bot, user_id=2001, team_id=1001, league=league)
    await run_xp(bot)
    return member
