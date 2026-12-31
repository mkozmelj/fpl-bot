"""The Squad to advise on: the one picked at the last deadline (the one before it after a Free
Hit, as the team goes back to it), with the transfers the Manager says they have made since. FPL
hides those until the next deadline.
"""

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace

from fplbot.advice.elite import XI_SLOTS
from fplbot.advice.gap import Backing
from fplbot.advice.outlook import Outlook, outlooks
from fplbot.companion.world import CompanionError, World
from fplbot.sources.footballer_search import search
from fplbot.sources.fpl import FplFootballer, FplPick, FplSource

FREE_HIT = "freehit"
_PER_CLUB = 3


@dataclass(frozen=True)
class AdvisedSquad:
    gameweek: int  # the deadline it was picked at
    chip: str | None  # the Chip played at the last deadline, a Free Hit included
    picks: tuple[FplPick, ...]
    transfers: tuple[tuple[int, int], ...] = ()  # (out, in) added by hand

    @property
    def backing(self) -> Backing:
        return Backing(
            frozenset(p.footballer_id for p in self.picks if p.slot <= XI_SLOTS),
            next((p.footballer_id for p in self.picks if p.is_captain), None),
        )

    def outlooks(self, world: World) -> list[Outlook]:
        footballers = world.footballers
        return outlooks(
            world.xp,
            world.next.id,
            (
                (
                    p.footballer_id,
                    footballers[p.footballer_id].position
                    if p.footballer_id in footballers
                    else None,
                    p.slot <= XI_SLOTS,
                )
                for p in self.picks
            ),
        )


async def advised_squad(fpl: FplSource, entry_id: int, last_gameweek: int) -> AdvisedSquad | None:
    """A team's Squad going into the next Gameweek; ``None`` if FPL has no picks for it."""
    played = None
    for gameweek in range(last_gameweek, 0, -1):
        picks = await fpl.picks(entry_id, gameweek)
        if picks is None:
            return None
        played = played or picks.active_chip
        if picks.active_chip != FREE_HIT:
            return AdvisedSquad(gameweek, played, picks.picks)
    return None


def with_transfers(
    squad: AdvisedSquad, sold: Sequence[str], bought: Sequence[str], world: World
) -> AdvisedSquad:
    """``squad`` after selling and buying the Footballers named (names or FPL IDs)."""
    if len(sold) != len(bought):
        raise CompanionError("Give as many --in as --out: every transfer swaps one for one.")
    if not sold:
        return squad
    everyone = world.footballers
    owned = {p.footballer_id for p in squad.picks}
    leaving = [find(name, (everyone[f] for f in owned if f in everyone)).id for name in sold]
    arriving = [find(name, everyone.values()).id for name in bought]
    kept = owned - set(leaving)
    for ids, flag in ((leaving, "--out"), (arriving, "--in")):
        if len(set(ids)) != len(ids):
            raise CompanionError(f"The same Footballer is named twice in {flag}.")
    if already := [world.name(f) for f in arriving if f in kept]:
        raise CompanionError(f"Already in the Squad: {', '.join(already)}.")
    pairs: list[tuple[int, int]] = []
    left = list(arriving)
    for out in leaving:
        same = [f for f in left if everyone[f].position == everyone[out].position]
        if not same:
            raise CompanionError(
                f"No incoming {everyone[out].position} for {world.name(out)}: "
                "a transfer keeps the position."
            )
        pairs.append((out, same[0]))
        left.remove(same[0])
    before = Counter(everyone[f].club for f in owned if f in everyone)
    after = Counter(everyone[f].club for f in [*kept, *arriving] if f in everyone)
    # One who changed clubs may already make a fourth: only adding to that is refused.
    if crowded := [club for club, n in after.items() if n > max(_PER_CLUB, before[club])]:
        raise CompanionError(f"More than {_PER_CLUB} Footballers from {', '.join(crowded)}.")
    incoming = dict(pairs)
    picks = tuple(
        replace(
            p,
            footballer_id=incoming[p.footballer_id],
            is_captain=False,
            is_vice_captain=False,
        )
        if p.footballer_id in incoming
        else p
        for p in squad.picks
    )
    return replace(squad, picks=picks, transfers=tuple(pairs))


def find(name: str, among: Iterable[FplFootballer]) -> FplFootballer:
    """The one Footballer called ``name`` (or with that FPL ID)."""
    candidates = list(among)
    if name.isdigit():
        found = [f for f in candidates if f.id == int(name)]
    else:
        found = search(candidates, name)
        exact = [f for f in found if f.web_name.casefold() == name.casefold()]
        found = exact or found
    if not found:
        raise CompanionError(f"No Footballer matches {name!r}.")
    if len(found) > 1:
        options = ", ".join(f"{f.web_name} ({f.club}, {f.id})" for f in found[:8])
        raise CompanionError(f"{name!r} could be: {options}. Use the number.")
    return found[0]


def chips_left(world: World, played: Mapping[int, str]) -> list[tuple[str, int]]:
    """The Chips still to play for the next Gameweek, with the last Gameweek of each.
    ``played``: the Chip by Gameweek."""
    return [
        (chip.name, chip.last)
        for chip in world.chips
        if chip.first <= world.next.id <= chip.last
        and not any(
            name == chip.name and chip.first <= gameweek <= chip.last
            for gameweek, name in played.items()
        )
    ]
