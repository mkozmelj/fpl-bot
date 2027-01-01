"""The commands' answers, as plain text. Every number carries what it rests on: the Gameweek,
the model and the sample's margin of error."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from fplbot.advice.bench import bench_advice
from fplbot.advice.captain import CaptainAdvice, TieBreak
from fplbot.advice.chances import Chances
from fplbot.advice.gap import Backing, Gap, GapLine, Shares, gap
from fplbot.advice.outlook import Outlook
from fplbot.clock import UK_ZONE
from fplbot.companion.leagues import RivalView
from fplbot.companion.squads import FREE_HIT, AdvisedSquad
from fplbot.companion.world import World
from fplbot.sources.fpl import FplEntry, FplFootballer, FplHistory, FplHistoryGameweek
from fplbot.store.elite import EliteFigures

CHIP_NAMES = {
    "wildcard": "Wildcard",
    "freehit": "Free Hit",
    "bboost": "Bench Boost",
    "3xc": "Triple Captain",
}
MOST_BACKED = 15


def chip_name(name: str) -> str:
    return CHIP_NAMES.get(name, name)


def header(title: str, world: World, squad: AdvisedSquad | None = None) -> list[str]:
    """What the answer is for and what it rests on."""
    deadline = world.next.deadline.astimezone(UK_ZONE).strftime("%a %d %b %H:%M")
    lines = [
        f"{title} for GW{world.next.id} (deadline {deadline} UK)",
        f"xP model: {world.xp.model}. FPL read {world.now:%Y-%m-%d %H:%M} UTC.",
    ]
    if squad is not None:
        lines.append(f"Squad: as picked for GW{squad.gameweek}{_changes(squad, world)}.")
        if squad.chip == FREE_HIT:
            lines.append("The Free Hit Squad is left out: the team goes back to this one.")
    return [*lines, *(f"Note: {note}" for note in world.notes), ""]


def _changes(squad: AdvisedSquad, world: World) -> str:
    if not squad.transfers:
        return ", without any transfer made since (add them with --out and --in)"
    swaps = ", ".join(f"{world.name(o)} -> {world.name(i)}" for o, i in squad.transfers)
    return f", with {swaps}"


def money(tenths: int) -> str:
    return f"£{tenths / 10:.1f}m"


def squad_report(
    world: World,
    entry: FplEntry,
    history: FplHistory | None,
    chips: Sequence[tuple[str, int]],
    squad: AdvisedSquad,
) -> str:
    lines = [*header("Squad", world, squad), *_team(entry, history)]
    if chips:
        left = ", ".join(f"{chip_name(name)} (until GW{last})" for name, last in chips)
        lines.append(f"Chips left: {left}")
        if expiring := [chip_name(name) for name, last in chips if last == world.next.id]:
            lines.append(f"LAST CHANCE: GW{world.next.id} is the last for {', '.join(expiring)}.")
    elif world.chips:
        lines.append("Chips left: none in this part of the season")
    outlooks = squad.outlooks(world)
    advice = bench_advice(outlooks)
    if advice is None:
        lines += ["", "No legal XI can be picked: FPL no longer lists some of the Squad."]
        lines += [_outlook(o, world) for o in outlooks]
    else:
        shape = "-".join(str(n) for n in advice.formation)
        lines += ["", f"Best XI ({shape}, {advice.xi_xp:.1f} xP before the captain):"]
        lines += [_outlook(o, world) for o in advice.xi]
        lines += ["", "Bench, in order:"]
        lines += [
            f"{_outlook(sub.outlook, world)}  needed {_percent(sub.p_needed or 0.0)}"
            for sub in (*advice.subs, advice.sub_goalkeeper)
        ]
        if advice.warning is not None:
            doubtful = (*advice.warning.uncovered, *advice.warning.short)
            names = ", ".join(world.name(o.footballer_id) for o in doubtful)
            lines.append(f"Warning: the bench can't be relied on to cover {names}.")
    return "\n".join([*lines, *_news((p.footballer_id for p in squad.picks), world)])


def _team(entry: FplEntry, history: FplHistory | None) -> list[str]:
    rank = f"{entry.overall_rank:,}" if entry.overall_rank else "none yet"
    lines = [f"{entry.team_name}: overall rank {rank}"]
    latest: FplHistoryGameweek | None = history.gameweeks[-1] if history else None
    if latest is not None:
        lines.append(
            f"GW{latest.gameweek}: {latest.points} points. At that deadline: Squad and bank "
            f"{money(latest.value)}, of which bank {money(latest.bank)}"
        )
    return lines


def _outlook(outlook: Outlook, world: World) -> str:
    footballer = world.footballers.get(outlook.footballer_id)
    who = f"{outlook.position or '?':<4}{world.name(outlook.footballer_id):<18}"
    club = footballer.club if footballer else "?"
    games = opponents(footballer, world) if footballer else "-"
    starts = _percent(outlook.start_probability)
    return f"  {who}{club:<5}{games:<16}{outlook.xp:>5.1f} xP  starts {starts:>4}"


def opponents(footballer: FplFootballer, world: World, gameweek: int | None = None) -> str:
    """His fixtures in ``gameweek`` (default: the next), e.g. "ARS (H)"; "blank" for none."""
    wanted = gameweek or world.next.id
    games = [
        f"{world.clubs.get(f.away_club_id, '?')} (H)"
        if f.home_club_id == footballer.club_id
        else f"{world.clubs.get(f.home_club_id, '?')} (A)"
        for f in world.fixtures
        if f.gameweek == wanted and footballer.club_id in (f.home_club_id, f.away_club_id)
    ]
    return ", ".join(games) or "blank"


def _news(footballers: Iterable[int], world: World) -> list[str]:
    lines: list[str] = []
    for footballer_id in footballers:
        footballer = world.footballers.get(footballer_id)
        if footballer is None or not footballer.news:
            continue
        unread = " [not counted in the xP]" if footballer_id in world.unread_news else ""
        lines.append(f"  {footballer.web_name}: {footballer.news}{unread}")
    return ["", "News:", *lines] if lines else []


def xp_report(world: World, footballers: Sequence[FplFootballer]) -> str:
    """Expected points over the horizon, one row per Footballer in the order given."""
    gameweeks = world.xp.gameweeks
    lines = [
        *header("Expected points", world),
        f"{'':<4}{'':<18}{'club':<5}{'price':>6}  "
        + "".join(f"{f'GW{g}':>6}" for g in gameweeks)
        + f"{'total*':>8}  next",
    ]
    for f in footballers:
        weeks = "".join(f"{world.xp.gameweek(f.id, g).xp:>6.1f}" for g in gameweeks)
        lines.append(
            f"{f.position:<4}{f.web_name:<18}{f.club:<5}{money(f.now_cost):>6}  "
            f"{weeks}{world.xp.decayed[f.id]:>8.1f}  {opponents(f, world)}"
        )
    lines.append("* later Gameweeks count for less")
    if world.xp.model == "baseline":
        lines.append(
            "The baseline doesn't look at opponents, only at blanks, doubles and news. "
            "The default, core, does, and passed the corrected backtest (evidence moderate)."
        )
    return "\n".join([*lines, *_news((f.id for f in footballers), world)])


def chances_report(
    world: World, gameweeks: Sequence[int], behind: Sequence[Chances], ahead: Sequence[Chances]
) -> str:
    """Who has returned less, and who more, than his chances were worth."""
    span = f"GW{gameweeks[0]}" if len(gameweeks) == 1 else f"GW{gameweeks[0]} to GW{gameweeks[-1]}"
    lines = [
        *header("Chances", world),
        f"Goals and assists against FPL's expected goals and assists, {span}.",
    ]
    lists = (
        ("Behind their chances (to keep in sight):", behind),
        ("Ahead of their chances (may not last):", ahead),
    )
    for title, rows in lists:
        lines += [
            "",
            title,
            f"{'':<4}{'':<18}{'club':<5}{'price':>6}{'mins':>6}{'G+A':>5}{'exp':>6}{'diff':>6}"
            f"{'xP':>6}  next",
        ]
        for row in rows:
            f = world.footballers.get(row.footballer_id)
            if f is None:  # left FPL's list since
                continue
            lines.append(
                f"{f.position:<4}{f.web_name:<18}{f.club:<5}{money(f.now_cost):>6}"
                f"{row.minutes:>6}{row.returns:>5}{row.expected:>6.1f}{row.difference:>+6.1f}"
                f"{world.next_xp(f.id):>6.1f}  {opponents(f, world)}"
            )
        if not rows:
            lines.append("  nobody")
    lines.append(
        "A gap says what has happened, not what will: finishing evens out slowly, and xP already"
        " counts chances (core) or points (baseline). Check minutes and news before buying."
    )
    shown = [row.footballer_id for row in (*behind, *ahead)]
    return "\n".join([*lines, *_news(shown, world)])


def captain_report(
    world: World, squad: AdvisedSquad, advice: CaptainAdvice, figures: EliteFigures | None
) -> str:
    lines = header("Captain", world, squad)
    for place, option in enumerate(advice.options, start=1):
        share = ""
        if figures is not None:
            shares = figures.footballers.get(option.footballer_id)
            share = f"  top {figures.cohort} captain {_percent(shares.captain if shares else 0.0)}"
        lines.append(f"{place}.{_outlook(option, world)}{share}")
    vice = advice.vice
    lines.append(f"Vice-captain: {world.name(vice.footballer_id) if vice else 'no safe option'}")
    if advice.tied:
        names = ", ".join(world.name(o.footballer_id) for o in advice.tied)
        lines.append(f"Too close to call on xP: {names}. {_tie(advice.tie_break, figures)}")
    if figures is None:
        lines.append("No Elite sample for the last deadline yet: run `elite` to add shares.")
    else:
        lines.append(f"Captain shares: {_sampled(figures)}")
    return "\n".join([*lines, *_news((o.footballer_id for o in advice.options), world)])


def _tie(tie_break: TieBreak | None, figures: EliteFigures | None) -> str:
    if tie_break is TieBreak.SHARE and figures is not None:
        return f"The top {figures.cohort} captained the first most."
    return "The higher xP goes first."


@dataclass(frozen=True)
class Comparison:
    """A Squad against a reference group: on who starts, and on the captain alone (which the
    first leaves out for a Footballer both start)."""

    overall: Gap
    captain: Gap


def compare(
    you: Backing, reference: Mapping[int, Shares], world: World, margin_of_error: float = 0.0
) -> Comparison:
    weights = {f: world.next_xp(f) for f in world.footballers}
    return Comparison(
        gap(you, reference, weights, margin_of_error=margin_of_error),
        gap(you, reference, weights, margin_of_error=margin_of_error, captain_only=True),
    )


def rivals_report(world: World, squad: AdvisedSquad, view: RivalView, result: Comparison) -> str:
    lines = [*header("Rivals", world, squad), f"{view.league.name}:"]
    rows = sorted([view.you, *(r.standing for r in view.rivals)], key=lambda r: r.position)
    squads = {r.standing.entry_id: r.squad for r in view.rivals}
    for row in rows:
        yours = row.entry_id == view.you.entry_id
        theirs = squad if yours else squads[row.entry_id]
        captain = theirs.backing.captain if theirs else None
        extra = f"captain {world.name(captain)}" if captain is not None else ""
        if theirs is not None and theirs.chip:
            extra += f", played {chip_name(theirs.chip)}"
        lines.append(
            f"  {row.rank:>4}  {row.team_name[:24]:<25}{row.points:>5} "
            f"({row.points - view.you.points:+d})  {'YOU  ' if yours else ''}{extra}"
        )
    unread = sum(r.squad is None for r in view.rivals)
    if unread:
        lines.append(f"  {unread} of their Squads could not be read and are left out below.")
    lines += _gap(world, result, f"these {len(view.rivals) - unread} Rivals")
    return "\n".join(lines)


def elite_report(
    world: World,
    figures: EliteFigures,
    yours: tuple[AdvisedSquad, Comparison] | None,
) -> str:
    lines = header("Elite", world, yours[0] if yours else None)
    lines += [f"Top {figures.cohort} at the GW{figures.gameweek} deadline: {_sampled(figures)}", ""]
    most = sorted(figures.footballers.items(), key=lambda kv: (-kv[1].ownership, kv[0]))
    owned = {p.footballer_id for p in yours[0].picks} if yours else set[int]()
    lines.append(f"  {'Most owned':<24}{'own':>5}{'start':>7}{'captain':>9}{'EO':>7}{'xP':>7}")
    for footballer, share in most[:MOST_BACKED]:
        mark = "  yours" if footballer in owned else ""
        lines.append(
            f"  {_with_club(footballer, world):<24}{_percent(share.ownership):>5}"
            f"{_percent(share.xi):>7}{_percent(share.captain):>9}{_percent(share.eo):>7}"
            f"{world.next_xp(footballer):>7.1f}{mark}"
        )
    captains = sorted(figures.footballers.items(), key=lambda kv: (-kv[1].captain, kv[0]))[:5]
    named = [f"{world.name(f)} {_percent(s.captain)}" for f, s in captains if s.captain > 0]
    lines += ["", f"Captains: {', '.join(named)}", f"Chips: {_chips(figures.chips)}"]
    if figures.chips.get(FREE_HIT):
        lines.append("Free Hit teams are counted with the Squad before it, which they go back to.")
    if yours is not None:
        lines += _gap(world, yours[1], f"the top {figures.cohort}")
    return "\n".join(lines)


def _with_club(footballer_id: int, world: World) -> str:
    footballer = world.footballers.get(footballer_id)
    return f"{world.name(footballer_id)} ({footballer.club if footballer else '?'})"


def _chips(chips: Mapping[str, float]) -> str:
    played = sorted(chips.items(), key=lambda kv: -kv[1])
    return ", ".join(f"{chip_name(c)} {_percent(share)}" for c, share in played) or "none played"


def _sampled(figures: EliteFigures) -> str:
    stopped = ", stopped early" if figures.partial else ""
    margin = f"±{100 * figures.margin_of_error:.0f} points"
    return f"{figures.sample_size} managers sampled{stopped}, shares {margin}"


def _gap(world: World, result: Comparison, group: str) -> list[str]:
    """Who you back and they don't, and the other way round, in xP for the next Gameweek."""
    if result.overall.empty and result.captain.empty:
        return ["", f"No difference with {group} worth showing."]
    lines = ["", f"Where you differ from {group} (points in GW{world.next.id}, on xP):"]
    for line in (*result.overall.you_back, *result.overall.they_back):
        you = "you captain" if line.you_captain else "you start" if line.you_start else "you don't"
        lines.append(
            f"{_edge(line, world)}{you}; they start {_percent(line.reference.xi)}, "
            f"captain {_percent(line.reference.captain)}"
        )
    if not result.captain.empty:
        lines.append("On the captain alone:")
    for line in (*result.captain.you_back, *result.captain.they_back):
        you = "you captain" if line.you_captain else "you don't"
        lines.append(f"{_edge(line, world)}{you}; they captain {_percent(line.reference.captain)}")
    return lines


def _edge(line: GapLine, world: World) -> str:
    return f"  {line.edge:+5.1f}  {_with_club(line.footballer_id, world):<24}"


def _percent(share: float) -> str:
    return f"{100 * share:.0f}%"
