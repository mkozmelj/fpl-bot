"""Starting XI, bench order and P(needed) (spec 43, "Captain and bench"; ticket 21): pure.

The XI is the legal formation (1 GKP, 3-5 DEF, 2-5 MID, 1-3 FWD) with the most xP, found by
enumerating the formations. The backup goalkeeper is the sub goalkeeper.

**Autosubs**, as FPL applies them: a starter who doesn't play is replaced by a sub who does, in
bench order, as long as the formation stays legal. A Footballer "plays" with his start
probability, independently of the others.

**P(needed)** of a sub is the chance that a place is open for him: that, after the subs ahead of
him who play have come on, he could still legally replace a starter who doesn't. It is summed
exactly over every way the starters and the subs ahead can turn out. The outfield order is built
one place at a time: each place goes to the sub left with the highest P(needed) there times his
xP if he plays.

A starter is **likely to blank** below ``AdviceSettings.blank_start_probability``. A warning is
due when such starters can't all be replaced by legal autosubs from subs who aren't themselves
likely to blank.
"""

from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from itertools import combinations, product
from math import prod

from fplbot.advice.outlook import Chip, Outlook
from fplbot.prediction.settings import DEFAULT_ADVICE_SETTINGS, AdviceSettings

GOALKEEPER = "GKP"
OUTFIELD = ("DEF", "MID", "FWD")
_FEWEST = (3, 2, 1)  # of each outfield position in a legal XI
_MOST = (5, 5, 3)
_OUTFIELD_STARTERS = 10

type Formation = tuple[int, int, int]  # DEF, MID, FWD

FORMATIONS: tuple[Formation, ...] = tuple(
    (d, m, f)
    for d in range(_FEWEST[0], _MOST[0] + 1)
    for m in range(_FEWEST[1], _MOST[1] + 1)
    for f in range(_FEWEST[2], _MOST[2] + 1)
    if d + m + f == _OUTFIELD_STARTERS
)


@dataclass(frozen=True)
class Sub:
    outlook: Outlook
    p_needed: float | None  # None under Bench Boost: every sub scores

    @property
    def xp_if_plays(self) -> float:
        """His xP given that he plays (0 if he can't)."""
        chance = self.outlook.start_probability
        return self.outlook.xp / chance if chance > 0 else 0.0


@dataclass(frozen=True)
class BlankCover:
    """Starters likely to blank whom the bench can't be relied on to replace."""

    uncovered: tuple[Outlook, ...]  # no sub likely to play may legally replace him
    short: tuple[Outlook, ...]  # each could be replaced, but not all of them at once
    short_covered: int  # how many of ``short`` can be


@dataclass(frozen=True)
class BenchAdvice:
    xi: tuple[Outlook, ...]  # the goalkeeper, then DEF, MID and FWD, most xP first in each
    formation: Formation
    sub_goalkeeper: Sub
    subs: tuple[Sub, ...]  # the three outfield subs, in bench order
    warning: BlankCover | None
    chip: Chip

    @property
    def xi_xp(self) -> float:
        return sum(f.xp for f in self.xi)


def bench_advice(
    squad: Sequence[Outlook],
    settings: AdviceSettings = DEFAULT_ADVICE_SETTINGS,
    chip: Chip = Chip.NONE,
) -> BenchAdvice | None:
    """``squad``: the 15, ``starter`` saying who is in the current XI. ``None`` if their known
    positions don't make two goalkeepers and a legal XI (a position is unknown)."""
    best = best_xi(squad)
    if best is None:
        return None
    formation, xi = best
    goalkeeper = next(f for f in squad if f.position == GOALKEEPER and f not in xi)
    bench = [f for f in squad if f not in xi and f.position != GOALKEEPER]
    if chip == Chip.BENCH_BOOST:
        # Nobody needs to come on: the bench is listed as starters are chosen.
        boosted = tuple(Sub(f, None) for f in sorted(bench, key=_preference))
        return BenchAdvice(xi, formation, Sub(goalkeeper, None), boosted, None, chip)
    shape: dict[str, int] = dict(zip(OUTFIELD, formation, strict=True))
    subs = _ordered(bench, xi[1:], shape)
    return BenchAdvice(
        xi,
        formation,
        Sub(goalkeeper, 1 - xi[0].start_probability),
        subs,
        _blank_cover(xi, goalkeeper, [s.outlook for s in subs], shape, settings),
        chip,
    )


def best_xi(squad: Sequence[Outlook]) -> tuple[Formation, tuple[Outlook, ...]] | None:
    """The legal formation and XI with the most xP (the goalkeeper first, then by position);
    ``None`` as for ``bench_advice``."""
    by_position = {
        position: sorted((f for f in squad if f.position == position), key=_preference)
        for position in (GOALKEEPER, *OUTFIELD)
    }
    if len(by_position[GOALKEEPER]) != 2 or sum(map(len, by_position.values())) != len(squad):
        return None
    lineups: list[tuple[Formation, tuple[Outlook, ...]]] = []
    for formation in FORMATIONS:
        if all(len(by_position[p]) >= n for p, n in zip(OUTFIELD, formation, strict=True)):
            outfield = [
                f for p, n in zip(OUTFIELD, formation, strict=True) for f in by_position[p][:n]
            ]
            lineups.append((formation, (by_position[GOALKEEPER][0], *outfield)))
    if not lineups:
        return None
    return max(lineups, key=lambda lineup: _strength(lineup[1]))


def _preference(f: Outlook) -> tuple[float, float, bool, int]:
    """Most xP first; between equals the likelier starter, then the one already in the XI."""
    return (-f.xp, -f.start_probability, not f.starter, f.footballer_id)


def _strength(xi: Sequence[Outlook]) -> tuple[float, float, int]:
    # Rounded, so that adding the same values in another order can't decide.
    return (
        round(sum(f.xp for f in xi), 6),
        round(sum(f.start_probability for f in xi), 6),
        sum(f.starter for f in xi),
    )


def _ordered(
    bench: Sequence[Outlook], starters: Sequence[Outlook], shape: Mapping[str, int]
) -> tuple[Sub, ...]:
    absences = _absences(starters)
    left = list(bench)
    ordered: list[Sub] = []
    while left:
        ahead = [s.outlook for s in ordered]
        options = [Sub(f, _p_needed(f, ahead, absences, shape)) for f in left]
        best = max(options, key=_claim)
        ordered.append(best)
        left.remove(best.outlook)
    return tuple(ordered)


def _claim(sub: Sub) -> tuple[float, float, int]:
    """How strong his claim to the place is: P(needed) x xP if he plays."""
    return (
        round((sub.p_needed or 0.0) * sub.xp_if_plays, 9),
        sub.xp_if_plays,
        -sub.outlook.footballer_id,
    )


def _absences(starters: Sequence[Outlook]) -> list[tuple[Counter[str], float]]:
    """Every number of absent outfield starters per position, with its probability."""
    per_position: list[list[float]] = []
    for position in OUTFIELD:
        chances = [1.0]  # chances[n]: the probability that n are absent
        for f in starters:
            if f.position == position:
                plays = f.start_probability
                chances = [
                    stay * plays + gone * (1 - plays)
                    for stay, gone in zip([*chances, 0.0], [0.0, *chances], strict=True)
                ]
        per_position.append(chances)
    return [
        (
            Counter({p: n for p, (n, _) in zip(OUTFIELD, counts, strict=True)}),
            prod(chance for _, chance in counts),
        )
        for counts in product(*(list(enumerate(chances)) for chances in per_position))
    ]


def _p_needed(
    sub: Outlook,
    ahead: Sequence[Outlook],
    absences: Sequence[tuple[Counter[str], float]],
    shape: Mapping[str, int],
) -> float:
    total = 0.0
    for playing, chance in _turnouts(ahead):
        for absent, absence_chance in absences:
            on: list[str] = []
            for position in playing:
                if _can_all_come_on([*on, position], absent, shape):
                    on.append(position)
            if _can_all_come_on([*on, str(sub.position)], absent, shape):
                total += chance * absence_chance
    return total


def _turnouts(subs: Sequence[Outlook]) -> Iterator[tuple[list[str], float]]:
    """Every way ``subs`` can turn out: the positions of those who play, in bench order."""
    for plays in product((True, False), repeat=len(subs)):
        turnout = list(zip(subs, plays, strict=True))
        yield (
            [str(f.position) for f, on in turnout if on],
            prod(f.start_probability if on else 1 - f.start_probability for f, on in turnout),
        )


def _can_all_come_on(
    subs: Sequence[str], absent: Mapping[str, int], shape: Mapping[str, int]
) -> bool:
    """Whether subs of these positions can each replace a different absent outfield starter and
    leave a legal formation. (A Squad never has more of a position than a formation may.)"""
    on = Counter(subs)
    replaceable = (range(min(absent.get(p, 0), len(subs)) + 1) for p in OUTFIELD)
    return any(
        sum(replaced) == len(subs)
        and all(
            shape[p] - gone + on[p] >= fewest
            for p, gone, fewest in zip(OUTFIELD, replaced, _FEWEST, strict=True)
        )
        for replaced in product(*replaceable)
    )


def _blank_cover(
    xi: Sequence[Outlook],
    goalkeeper: Outlook,
    bench: Sequence[Outlook],
    shape: Mapping[str, int],
    settings: AdviceSettings,
) -> BlankCover | None:
    def likely_blank(f: Outlook) -> bool:
        return f.start_probability < settings.blank_start_probability

    covers = [str(f.position) for f in bench if not likely_blank(f)]
    uncovered = [xi[0]] if likely_blank(xi[0]) and likely_blank(goalkeeper) else []
    coverable: list[Outlook] = []
    for starter in filter(likely_blank, xi[1:]):
        alone = {str(starter.position): 1}
        if any(_can_all_come_on([cover], alone, shape) for cover in covers):
            coverable.append(starter)
        else:
            uncovered.append(starter)
    absent = Counter(str(f.position) for f in coverable)
    most = max(
        n
        for n in range(len(covers) + 1)
        if any(_can_all_come_on(chosen, absent, shape) for chosen in combinations(covers, n))
    )
    short = tuple(coverable) if most < len(coverable) else ()
    if not uncovered and not short:
        return None
    return BlankCover(tuple(uncovered), short, most if short else 0)
