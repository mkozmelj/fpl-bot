"""``python -m fplbot squad | xp | chances | captain | rivals | elite``: parse, read, print.

The team is ``--team`` or ``FPL_TEAM_ID``. Answers go to stdout, progress and problems to stderr.
"""

import argparse
import asyncio
import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from fplbot.advice.captain import captain_advice, elite_cohort
from fplbot.advice.chances import Chances, ahead, behind, chances, latest
from fplbot.advice.gap import Shares, shares_of
from fplbot.backtest.files import PoliteDownloader
from fplbot.clock import Clock, SystemClock
from fplbot.companion import report
from fplbot.companion.elite import (
    COHORTS,
    DEFAULT_SAMPLE,
    Draw,
    KeptSample,
    random_draw,
    sample_elite,
)
from fplbot.companion.files import DEFAULT_DATA_DIR, DataDir
from fplbot.companion.leagues import chosen_league, rival_view
from fplbot.companion.squads import AdvisedSquad, advised_squad, chips_left, find, with_transfers
from fplbot.companion.world import CompanionError, Fetch, World, load_world
from fplbot.prediction.settings import MODEL_IN_USE
from fplbot.sources.football_data import FOOTBALL_DATA_POLITENESS, FootballDataSource
from fplbot.sources.fpl import FplEntry, FplFootballer, FplSource, FplTransport, PoliteFplClient
from fplbot.sources.live import FOOTBALL_DATA, HttpxTransport
from fplbot.sources.polite import PoliteClient, SourceError, Transport
from fplbot.store.elite import EliteFigures

COMMANDS = ("squad", "xp", "chances", "captain", "rivals", "elite")
_TEAM_VARIABLE = "FPL_TEAM_ID"


@dataclass(frozen=True)
class Edges:
    """What the commands reach the outside world through; tests swap them."""

    fpl: FplTransport
    football_data: Transport
    fetch: Fetch
    clock: Clock
    draw: Draw = random_draw


def main(argv: Sequence[str]) -> int:
    args = _parser().parse_args(argv)
    try:
        print(asyncio.run(_live(args)))
    except (CompanionError, SourceError) as error:
        _say(f"{type(error).__name__}: {error}" if isinstance(error, SourceError) else str(error))
        return 1
    return 0


async def _live(args: argparse.Namespace) -> str:
    fpl, football_data = HttpxTransport(), HttpxTransport(FOOTBALL_DATA)
    try:
        return await run(args, Edges(fpl, football_data, PoliteDownloader(), SystemClock()))
    finally:
        await fpl.aclose()
        await football_data.aclose()


async def answer(argv: Sequence[str], edges: Edges) -> str:
    """The answer to a command line (the tests' way in)."""
    return await run(_parser().parse_args(argv), edges)


async def run(args: argparse.Namespace, edges: Edges) -> str:
    files = DataDir(args.data_dir)
    fpl = FplSource(PoliteFplClient(edges.fpl, edges.clock))
    football_data = FootballDataSource(
        PoliteClient(edges.football_data, edges.clock, FOOTBALL_DATA_POLITENESS)
    )
    team = _team(args)  # before any request: a missing team is a usage mistake
    world = await load_world(fpl, football_data, files, edges.fetch, edges.clock.now(), args.model)
    if args.command == "xp":
        return report.xp_report(world, _chosen(args, world))
    if args.command == "chances":
        return _chances(args, world)
    if world.last is None:
        raise CompanionError("No deadline has passed yet this season: no Squad is public.")
    last = world.last.id
    if args.command == "elite" and team is None:
        figures = await _figures(args, edges, fpl, files, world, last)
        return report.elite_report(world, figures, None)
    if team is None:
        raise CompanionError(f"Which team? Pass --team ID or set {_TEAM_VARIABLE}.")
    entry = await fpl.team(team)
    if entry is None:
        raise CompanionError(f"FPL has no team {team}.")
    picked = await advised_squad(fpl, team, last)
    if picked is None:
        raise CompanionError(f"FPL shows no Squad for team {team} at the GW{last} deadline.")
    squad = with_transfers(picked, args.sold, args.bought, world)
    match args.command:
        case "squad":
            history = await fpl.history(team)
            weeks = history.gameweeks if history else ()
            played = {w.gameweek: w.chip for w in weeks if w.chip}
            return report.squad_report(world, entry, history, chips_left(world, played), squad)
        case "captain":
            return _captain(world, files, entry, squad, last)
        case "rivals":
            league = chosen_league(entry, args.league)
            view = await rival_view(fpl, entry, league, last, everyone=args.all)
            reference = shares_of(r.squad.backing for r in view.rivals if r.squad)
            result = report.compare(squad.backing, reference, world)
            return report.rivals_report(world, squad, view, result)
        case _:
            figures = await _figures(args, edges, fpl, files, world, last)
            shares = {f: Shares(s.xi, s.captain) for f, s in figures.footballers.items()}
            result = report.compare(squad.backing, shares, world, figures.margin_of_error)
            return report.elite_report(world, figures, (squad, result))


def _captain(world: World, files: DataDir, entry: FplEntry, squad: AdvisedSquad, last: int) -> str:
    # The cohort matching the team's rank, else whichever has been sampled.
    preferred = elite_cohort(entry.overall_rank)
    cohorts = [preferred, *(c for c in COHORTS if c != preferred)]
    sampled = (files.elite(world.season, last, cohort) for cohort in cohorts)
    figures = next((f for f in sampled if f is not None), None)
    shares = {f: s.captain for f, s in figures.footballers.items()} if figures else None
    advice = captain_advice(squad.outlooks(world), shares)
    return report.captain_report(world, squad, advice, figures)


async def _figures(
    args: argparse.Namespace,
    edges: Edges,
    fpl: FplSource,
    files: DataDir,
    world: World,
    gameweek: int,
) -> EliteFigures:
    """The cohort's sample at the last deadline: the Squads kept, and as many more as
    ``--sample`` asks for."""
    cohort: str = args.cohort
    kept = KeptSample(files, world.season, gameweek, cohort)
    if args.refresh:
        kept.clear()
    figures = await sample_elite(
        fpl, cohort, gameweek, args.sample, kept, progress=_say, draw=edges.draw
    )
    files.save_elite(world.season, figures)
    return figures


def _chances(args: argparse.Namespace, world: World) -> str:
    """Who is behind and who is ahead of his chances, over the latest Gameweeks asked for."""
    recorded = sorted({row.gameweek for row in world.stats})
    if not recorded:
        raise CompanionError("No Gameweek has finished yet this season: no chances to count.")
    gameweeks = latest(recorded, None if args.season else args.last)
    passing = {f.id for f in _passing(args, world)}
    totals = {f: c for f, c in chances(world.stats, gameweeks).items() if f in passing}

    def top(rows: list[Chances]) -> list[Chances]:
        return rows[: args.top]

    return report.chances_report(world, gameweeks, top(behind(totals)), top(ahead(totals)))


def _passing(args: argparse.Namespace, world: World) -> list[FplFootballer]:
    """The Footballers that pass the position, club and price filters."""
    club: str | None = args.club.upper() if args.club else None
    if club is not None and club not in world.clubs.values():
        raise CompanionError(f"No club {club}. Clubs: {', '.join(sorted(world.clubs.values()))}.")
    return [
        f
        for f in world.footballers.values()
        if (args.position is None or f.position == args.position)
        and (club is None or f.club == club)
        and (args.max_price is None or f.now_cost <= round(10 * args.max_price))
    ]


def _chosen(args: argparse.Namespace, world: World) -> list[FplFootballer]:
    """The Footballers named, else the best that pass the filters, most xP over the horizon
    first."""
    everyone = world.footballers.values()
    if args.names:
        chosen = {f.id: f for f in (find(name, everyone) for name in args.names)}
        return sorted(chosen.values(), key=lambda f: -world.xp.decayed[f.id])
    passing = _passing(args, world)
    return sorted(passing, key=lambda f: (-world.xp.decayed[f.id], f.id))[: args.top]


def _team(args: argparse.Namespace) -> int | None:
    if args.command in ("xp", "chances"):
        return None
    given: int | None = args.team
    if given is not None:
        return given
    variable = os.environ.get(_TEAM_VARIABLE, "").strip()
    if not variable:
        if args.command == "elite":
            return None
        raise CompanionError(f"Which team? Pass --team ID or set {_TEAM_VARIABLE}.")
    if not variable.isdigit():
        raise CompanionError(f"{_TEAM_VARIABLE} must be a number.")
    return int(variable)


def _positive(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


def _parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    common.add_argument("--model", choices=("baseline", "core"), default=MODEL_IN_USE)
    squad = argparse.ArgumentParser(add_help=False)
    squad.add_argument("--team", type=_positive, help=f"FPL team ID (default: ${_TEAM_VARIABLE})")
    squad.add_argument(
        "--out", dest="sold", action="append", default=[], help="sold since the last deadline"
    )
    squad.add_argument(
        "--in", dest="bought", action="append", default=[], help="bought since the last deadline"
    )
    parser = argparse.ArgumentParser(prog="python -m fplbot")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("squad", parents=[common, squad], help="best XI, bench, Chips and news")
    commands.add_parser("captain", parents=[common, squad], help="captain and vice-captain")
    filters = argparse.ArgumentParser(add_help=False)
    filters.add_argument("--position", type=str.upper, choices=("GKP", "DEF", "MID", "FWD"))
    filters.add_argument("--club", help="short name, e.g. ARS")
    filters.add_argument("--max-price", type=float, help="in millions, e.g. 7.5")
    xp = commands.add_parser(
        "xp", parents=[common, filters], help="expected points, next 5 Gameweeks"
    )
    xp.add_argument("names", nargs="*", help="names or FPL IDs (default: the best)")
    xp.add_argument("--top", type=_positive, default=20)
    luck = commands.add_parser(
        "chances", parents=[common, filters], help="returns against expected goals and assists"
    )
    luck.add_argument("--last", type=_positive, default=6, help="finished Gameweeks counted")
    luck.add_argument("--season", action="store_true", help="count the whole season instead")
    luck.add_argument("--top", type=_positive, default=10, help="rows in each list")
    rivals = commands.add_parser("rivals", parents=[common, squad], help="Mini-league Rivals")
    rivals.add_argument("--league", type=_positive, help="default: the first classic one")
    rivals.add_argument("--all", action="store_true", help="the whole table page, not the nearest")
    elite = commands.add_parser("elite", parents=[common, squad], help="what top managers do")
    elite.add_argument("--cohort", choices=tuple(COHORTS), default="10k")
    elite.add_argument(
        "--sample",
        type=_positive,
        default=DEFAULT_SAMPLE,
        help="managers in the sample; the cohort's size reads every team",
    )
    elite.add_argument(
        "--refresh", action="store_true", help="drop the kept Squads and sample again"
    )
    return parser


def _say(line: str) -> None:
    print(line, file=sys.stderr)
