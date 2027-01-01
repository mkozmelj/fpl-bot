"""The companion commands, through their command line: recorded FPL answers in, text out. No
database, network or real clock."""

import json
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import httpx
import pytest

from fplbot.companion.cli import Edges, answer
from fplbot.companion.world import CompanionError
from fplbot.sources.fake import FakeFootballDataTransport, FakeFplTransport
from fplbot.sources.football_data import club_id_of
from fplbot.sources.fpl import FplBlocked, FplResponse
from tests.advice_world import answer as fpl_answer
from tests.advice_world import recorded, script_world
from tests.harness import BotHarness

NOW = datetime(2026, 11, 19, 18, 0, tzinfo=UTC)  # GW10 is the last deadline, GW11 the next
XP = {
    **{201: 3.0, 203: 2.0, 204: 2.1, 205: 2.2, 206: 2.3, 102: 6.0, 208: 4.0, 209: 3.9, 210: 3.8},
    **{103: 1.0, 212: 5.0, 202: 1.5, 207: 1.1, 211: 1.2, 213: 4.5, 101: 3.5},
}
OLD_TOTALS = b"id,code,minutes,starts\n1,90102,3000,34\n"


class InstantClock:
    """Waiting moves time on at once."""

    def __init__(self) -> None:
        self.time = NOW

    def now(self) -> datetime:
        return self.time

    async def sleep(self, seconds: float) -> None:
        self.time += timedelta(seconds=max(seconds, 0))


class Companion:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.clock = InstantClock()
        self.fpl = FakeFplTransport(clock=self.clock)
        self.football_data = FakeFootballDataTransport(clock=self.clock)
        self.fetched: list[str] = []
        self.script(XP)

    def script(self, xp: Mapping[int, float], **world: Any) -> None:
        script_world(cast(BotHarness, SimpleNamespace(fpl=self.fpl)), xp, **world)

    def edit_bootstrap(self, **changes: Any) -> None:
        response = self.fpl._scripted["bootstrap-static"][0]  # pyright: ignore[reportPrivateUsage]
        self.fpl.respond("bootstrap-static/", fpl_answer({**response.json(), **changes}))

    def fetch(self, url: str) -> bytes:
        self.fetched.append(url)
        return OLD_TOTALS

    async def ask(self, *argv: str) -> str:
        edges = Edges(self.fpl, self.football_data, self.fetch, self.clock, draw=first)
        return await answer([*argv, "--data-dir", str(self.data_dir)], edges)


def first(items: Sequence[int], n: int) -> Sequence[int]:
    return items[:n]


def picks(footballers: Sequence[int], *, captain: int, chip: str | None = None) -> FplResponse:
    return fpl_answer(
        {
            "active_chip": chip,
            "picks": [
                {
                    "element": f,
                    "position": slot,
                    "multiplier": 2 if f == captain else int(slot <= 11),
                    "is_captain": f == captain,
                    "is_vice_captain": False,
                }
                for slot, f in enumerate(footballers, start=1)
            ],
        }
    )


SQUAD = [201, 203, 204, 205, 206, 102, 208, 209, 210, 103, 212, 202, 207, 211, 213]
TEMPLATE = [101, 203, 204, 205, 206, 102, 208, 209, 210, 213, 212, 202, 207, 211, 103]


@pytest.fixture
def companion(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Companion:
    monkeypatch.delenv("FPL_TEAM_ID", raising=False)
    return Companion(tmp_path)


def line_with(text: str, wanted: str) -> str:
    return next(line for line in text.splitlines() if wanted in line)


async def test_squad_shows_the_best_xi_and_the_bench(companion: Companion) -> None:
    reply = await companion.ask("squad", "--team", "1001")
    assert "Squad for GW11 (deadline Sat 21 Nov 11:00 UK)" in reply
    assert "as picked for GW10" in reply
    assert "overall rank 84,213" in reply
    assert "bank £0.3m" in reply
    xi, bench = reply.split("Bench, in order:")
    assert "Lastpick" in xi  # benched at the deadline, but worth more than Placeholder
    assert "Placeholder" in bench
    assert "OP4 (H)" in line_with(xi, "Fakesson")


async def test_chips_left_and_the_last_chance_to_play_them(companion: Companion) -> None:
    def window(name: str, start: int, stop: int) -> dict[str, Any]:
        return {"name": name, "start_event": start, "stop_event": stop}

    companion.edit_bootstrap(
        chips=[
            window("wildcard", 2, 11),  # played in GW9
            window("bboost", 1, 11),
            window("3xc", 1, 12),
            window("freehit", 12, 12),
        ]
    )
    reply = await companion.ask("squad", "--team", "1001")
    assert "Chips left: Bench Boost (until GW11), Triple Captain (until GW12)" in reply
    assert "LAST CHANCE: GW11 is the last for Bench Boost." in reply


async def test_the_team_can_come_from_the_environment(
    companion: Companion, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(CompanionError, match="FPL_TEAM_ID"):
        await companion.ask("squad")
    assert companion.fpl.requests == []
    monkeypatch.setenv("FPL_TEAM_ID", "1001")
    assert "Alex's Aces" in await companion.ask("squad")


async def test_transfers_made_since_the_deadline_are_added(companion: Companion) -> None:
    companion.script(XP, clubs={101: 3})  # Gatekeep's club, so no club gains a Footballer
    reply = await companion.ask(
        "captain", "--team", "1001", "--out", "Gatekeep", "--in", "testkeeper"
    )
    assert "with Gatekeep -> Testkeeper" in reply
    squad = await companion.ask("squad", "--team", "1001", "--out", "201", "--in", "101")
    assert "Testkeeper" in squad
    assert "GKP Gatekeep" not in squad


@pytest.mark.parametrize(
    ("transfers", "problem"),
    [
        (["--out", "Gatekeep"], "as many --in as --out"),
        (["--out", "Gatekeep", "--in", "Fakesson"], "Already in the Squad"),
        (["--out", "Fakesson", "--in", "Testkeeper"], "keeps the position"),
        (["--out", "Testkeeper", "--in", "Gatekeep"], "No Footballer matches"),
        (["--out", "Gatekeep", "--in", "Testkeeper"], "could be"),
    ],
)
async def test_transfers_that_make_no_sense(
    companion: Companion, transfers: list[str], problem: str
) -> None:
    if problem == "could be":
        elements = recorded("bootstrap-static")["elements"]
        companion.edit_bootstrap(
            elements=[*elements, {**elements[0], "id": 301, "web_name": "Testkeeper"}]
        )
    with pytest.raises(CompanionError, match=problem):
        await companion.ask("squad", "--team", "1001", *transfers)


async def test_a_fourth_footballer_from_one_club_is_refused(companion: Companion) -> None:
    clubs = {f: 4 + i // 3 for i, f in enumerate(SQUAD)} | {101: 5}
    companion.script(XP, clubs=clubs)
    teams = recorded("bootstrap-static")["teams"]
    companion.edit_bootstrap(
        teams=[{**teams[0], "id": n, "name": f"C{n}", "short_name": f"C{n}"} for n in range(1, 9)]
    )
    with pytest.raises(CompanionError, match="More than 3 Footballers from C5"):
        await companion.ask("squad", "--team", "1001", "--out", "Gatekeep", "--in", "Testkeeper")


async def test_after_a_free_hit_the_squad_before_it_is_used(companion: Companion) -> None:
    companion.fpl.respond(
        "entry/1001/event/10/picks/", picks(TEMPLATE, captain=212, chip="freehit")
    )
    companion.fpl.respond("entry/1001/event/9/picks/", picks(SQUAD, captain=102))
    reply = await companion.ask("squad", "--team", "1001")
    assert "as picked for GW9" in reply
    assert "Free Hit Squad is left out" in reply
    assert "Gatekeep" in reply


async def test_xp_lists_the_best_that_pass_the_filters(companion: Companion) -> None:
    reply = await companion.ask("xp", "--position", "mid", "--top", "2", "--model", "baseline")
    rows = [line for line in reply.splitlines() if line.startswith("MID")]
    assert [row.split()[1] for row in rows] == ["Fakesson", "Passmore"]
    assert "6.0" in rows[0]
    assert "GW11" in reply


async def test_core_is_the_default_model_and_baseline_the_second_opinion(
    companion: Companion,
) -> None:
    default = await companion.ask("xp", "--top", "1")
    assert "xP model: core." in default
    assert "doesn't look at opponents" not in default

    baseline = await companion.ask("xp", "--top", "1", "--model", "baseline")
    assert "xP model: baseline." in baseline
    assert "baseline doesn't look at opponents" in baseline


async def test_chances_lists_who_is_behind_and_who_is_ahead_of_his_chances(
    companion: Companion,
) -> None:
    bootstrap = recorded("bootstrap-static")
    stats = recorded("event/10/live")["elements"][0]["stats"]
    played = {**stats, "minutes": 90, "starts": 1, "total_points": 0}
    wasteful = {**played, "expected_goals": "0.80", "expected_assists": "0.00"}
    clinical = {**played, "goals_scored": 1, "expected_goals": "0.20", "expected_assists": "0.00"}
    special = {212: wasteful, 102: clinical}
    everyone = {
        "elements": [
            {"id": e["id"], "stats": special.get(e["id"], played)} for e in bootstrap["elements"]
        ]
    }
    for gameweek in range(6, 11):
        companion.fpl.respond(f"event/{gameweek}/live/", fpl_answer(everyone))

    reply = await companion.ask("chances", "--last", "3")
    assert "GW8 to GW10" in reply
    behind, ahead = reply.split("Ahead of their chances")
    assert line_with(behind, "Strikewell").split()[-6:-3] == ["0", "2.4", "-2.4"]
    assert line_with(ahead, "Fakesson").split()[-6:-3] == ["3", "0.6", "+2.4"]
    assert "Fakesson" not in behind
    assert "Strikewell" not in ahead

    season = await companion.ask("chances", "--season", "--position", "fwd")
    assert "GW6 to GW10" in season
    assert "-4.0" in line_with(season, "Strikewell")
    assert "Fakesson" not in season  # a midfielder


async def test_xp_of_named_footballers_carries_their_news(companion: Companion) -> None:
    bootstrap = recorded("bootstrap-static")
    news = {102: "Knee injury - Unknown return date", 212: "Personal reasons"}
    companion.edit_bootstrap(
        elements=[
            {**e, "status": "i" if e["id"] in news else "a", "news": news.get(e["id"], "")}
            for e in bootstrap["elements"]
        ]
    )
    reply = await companion.ask("xp", "Fakesson", "212")
    assert " 0.0" in line_with(reply, "MID")
    assert "Fakesson: Knee injury - Unknown return date" in reply
    assert "Strikewell: Personal reasons [not counted in the xP]" in reply


async def test_finished_gameweeks_and_old_totals_are_read_once(companion: Companion) -> None:
    await companion.ask("xp")
    await companion.ask("xp")
    paths = companion.fpl.requested_paths
    assert paths.count("event/10/live") == 1
    assert paths.count("bootstrap-static") == 2  # news and prices are always fresh
    assert len(companion.fetched) == 1
    assert "2025-26/players_raw.csv" in companion.fetched[0]


async def test_a_gameweek_fpl_has_not_checked_is_read_again(companion: Companion) -> None:
    events = recorded("bootstrap-static")["events"]
    companion.edit_bootstrap(events=[{**e, "data_checked": e["id"] < 10} for e in events])
    await companion.ask("xp")
    await companion.ask("xp")
    assert companion.fpl.requested_paths.count("event/10/live") == 2


async def test_the_optional_sources_can_fail(
    companion: Companion, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(url: str) -> bytes:
        raise httpx.ConnectError("no route")

    monkeypatch.setattr(companion, "fetch", refuse)
    companion.football_data.respond("mmz4281/2627/E0.csv", FplResponse(403))
    reply = await companion.ask("xp")
    assert "No betting odds" in reply
    assert "No 2025-26 totals" in reply
    assert "Fakesson" in reply


async def test_fpl_refusing_stops_the_command(companion: Companion) -> None:
    companion.fpl.respond("fixtures/", FplResponse(403))
    with pytest.raises(FplBlocked):
        await companion.ask("xp")


async def test_rivals_compares_with_the_nearest(companion: Companion) -> None:
    for rival in (3001, 3002, 3004, 1002):
        companion.fpl.respond(f"entry/{rival}/event/10/picks/", picks(TEMPLATE, captain=212))
    reply = await companion.ask("rivals", "--team", "1001", "--model", "baseline")
    assert "Office League:" in reply
    assert "YOU  captain Fakesson" in line_with(reply, "Alex's Aces")
    assert "(+28)" in line_with(reply, "Dave's Dynamos")
    assert "Marko's Men" not in reply  # three places below
    overall, captains = reply.split("On the captain alone:")
    assert "you start; they start 0%" in line_with(overall, "Gatekeep (")
    assert "you don't; they start 100%" in line_with(overall, "Lastpick (")
    assert "+6.0" in line_with(captains, "you captain; they captain 0%")
    assert "-5.0" in line_with(captains, "you don't; they captain 100%")


async def test_rivals_in_a_league_the_team_is_not_in(companion: Companion) -> None:
    with pytest.raises(CompanionError, match="not in Mini-league 999"):
        await companion.ask("rivals", "--team", "1001", "--league", "999")


def script_overall_league(companion: Companion, managers: int = 50) -> None:
    table = recorded("leagues-classic/501/standings")
    row = table["standings"]["results"][0]
    for page in range(1, 21):
        rows = [{**row, "entry": 5000 + 50 * (page - 1) + n} for n in range(managers)]
        path = "leagues-classic/314/standings/" + (f"?page_standings={page}" if page > 1 else "")
        companion.fpl.respond(
            path, fpl_answer({**table, "standings": {**table["standings"], "results": rows}})
        )


async def test_elite_samples_once_and_captain_uses_it(companion: Companion) -> None:
    script_overall_league(companion)
    for entry in range(5000, 5058):
        captain = 212 if entry % 4 else 102
        companion.fpl.respond(
            f"entry/{entry}/event/10/picks/", picks(TEMPLATE, captain=captain, chip="3xc")
        )
    argv = ("elite", "--team", "1001", "--cohort", "1k", "--sample", "16")
    reply = await companion.ask(*argv)
    assert "Top 1k at the GW10 deadline: 16 managers sampled" in reply
    assert "Captains: Strikewell" in reply
    assert "Chips: Triple Captain 100%" in reply
    assert "yours" in line_with(reply, "Fakesson (")
    assert "yours" not in line_with(reply, "Testkeeper (")
    requests = len(companion.fpl.requests)
    assert await companion.ask(*argv) != ""
    sampled_again = [p for p in companion.fpl.requested_paths[requests:] if "entry/50" in p]
    assert sampled_again == []
    captain_reply = await companion.ask("captain", "--team", "1001")
    assert "top 1k captain" in line_with(captain_reply, "1.")
    kept = (companion.data_dir / "2026-27/elite/gw10-1k.json").read_text()
    assert "5000" not in json.dumps(json.loads(kept))  # the figures name no sampled team
    squads = (companion.data_dir / "2026-27/elite/gw10-1k-squads.jsonl").read_text()
    assert [json.loads(line)["entry"] for line in squads.splitlines()] == list(range(5000, 5016))


async def test_elite_without_a_team_shows_no_gap(companion: Companion) -> None:
    script_overall_league(companion)
    for entry in range(5000, 5058):
        companion.fpl.respond(f"entry/{entry}/event/10/picks/", picks(TEMPLATE, captain=212))
    reply = await companion.ask("elite", "--cohort", "1k", "--sample", "8")
    assert "Most owned" in reply
    assert "differ" not in reply


def sampled_teams(companion: Companion, since: int = 0) -> list[str]:
    return [p for p in companion.fpl.requested_paths[since:] if p.startswith("entry/50")]


async def test_elite_stopped_half_way_resumes_and_a_larger_sample_adds_to_it(
    companion: Companion,
) -> None:
    script_overall_league(companion)
    for entry in range(5000, 5012):
        response = picks(TEMPLATE, captain=212) if entry < 5005 else FplResponse(403)
        companion.fpl.respond(f"entry/{entry}/event/10/picks/", response)
    argv = ("elite", "--cohort", "1k", "--sample", "8")
    assert "5 managers sampled, stopped early" in await companion.ask(*argv)
    for entry in range(5000, 5012):  # a kept Squad is not read again: it would now fail
        response = FplResponse(403) if entry < 5005 else picks(TEMPLATE, captain=212)
        companion.fpl.respond(f"entry/{entry}/event/10/picks/", response)
    requests = len(companion.fpl.requests)
    reply = await companion.ask(*argv)
    assert "8 managers sampled, shares" in reply
    assert len(sampled_teams(companion, requests)) == 3
    requests = len(companion.fpl.requests)
    assert "12 managers sampled, shares" in await companion.ask(*argv[:-1], "12")
    assert len(sampled_teams(companion, requests)) == 4
    standings = [p for p in companion.fpl.requested_paths if p.startswith("leagues-classic/314")]
    assert len(standings) == 1  # the standings page is kept too
    with pytest.raises(FplBlocked):  # --refresh drops the kept Squads
        await companion.ask(*argv, "--refresh")


async def test_elite_with_too_few_read_is_not_published(companion: Companion) -> None:
    script_overall_league(companion)
    companion.fpl.respond("entry/5000/event/10/picks/", picks(TEMPLATE, captain=212))
    companion.fpl.respond("entry/5001/event/10/picks/", FplResponse(403))
    with pytest.raises(FplBlocked):
        await companion.ask("elite", "--cohort", "1k", "--sample", "8")


async def test_elite_counts_a_free_hit_team_with_the_squad_before_it(companion: Companion) -> None:
    script_overall_league(companion)
    companion.fpl.respond("entry/5000/event/10/picks/", picks(SQUAD, captain=102, chip="freehit"))
    companion.fpl.respond("entry/5000/event/9/picks/", picks(TEMPLATE, captain=212))
    companion.fpl.respond("entry/5001/event/10/picks/", picks(TEMPLATE, captain=212))
    reply = await companion.ask("elite", "--cohort", "1k", "--sample", "2")
    assert "Captains: Strikewell 100%" in reply
    assert "Chips: Free Hit 50%" in reply
    assert "Free Hit teams are counted with the Squad before it" in reply


@pytest.mark.parametrize(
    ("csv_name", "fpl_name"),
    [("Coventry", "Coventry City"), ("Hull", "Hull City"), ("Ipswich", "Ipswich Town")],
)
def test_promoted_clubs_are_matched_by_name(csv_name: str, fpl_name: str) -> None:
    assert club_id_of(csv_name, {fpl_name: 7}) == 7
    assert club_id_of(csv_name, {csv_name: 8}) == 8  # FPL's short form in earlier seasons
