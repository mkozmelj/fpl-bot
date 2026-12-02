"""Captain and vice-captain (spec 43, "Captain and bench"; ticket 21): pure.

The captain is the highest next-Gameweek xP. Options within the tie band of the top one are tied
and the higher captain share among a reference group decides (for the Overall rank Goal: the
Elite cohort matching the Member's rank); without shares, or with level ones, the higher xP wins.
There is no EO risk term. The vice-captain is the best-xP starter who shares no match with the
captain (neither of a double's two) and starts with at least the floor probability. A starter is
one in the XI ``/bench`` recommends (``bench.py``), so that the two commands agree.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from fplbot.advice.bench import best_xi
from fplbot.advice.outlook import Chip, Outlook
from fplbot.prediction.settings import DEFAULT_ADVICE_SETTINGS, AdviceSettings

TOP_OPTIONS = 3
# Stored xP is single precision: a difference of exactly the tie band must still count as tied.
ROUNDING = 1e-4
# Elite cohorts, as the sampler stores them, and the overall rank up to which a Member is
# compared with the narrower one.
TOP_10K = "10k"
TOP_100K = "100k"
_COMPARED_WITH_TOP_10K = 100_000


class TieBreak(StrEnum):
    """What decided between tied captain options."""

    SHARE = "share"  # the pick's captain share is the highest
    LEVEL_SHARES = "level_shares"  # shares don't separate the pick: higher xP
    NO_SHARES = "no_shares"  # no current shares at all: higher xP


@dataclass(frozen=True)
class CaptainAdvice:
    options: tuple[Outlook, ...]  # the best ``TOP_OPTIONS``, the recommended captain first
    tied: tuple[Outlook, ...]  # every option within the tie band, the pick first; empty if clear
    tie_break: TieBreak | None  # None when the captain is clear
    vice: Outlook | None  # None if no starter passes the rule
    chip: Chip

    @property
    def captain(self) -> Outlook:
        return self.options[0]

    @property
    def multiplier(self) -> int:
        return 3 if self.chip == Chip.TRIPLE_CAPTAIN else 2


def captain_advice(
    candidates: Sequence[Outlook],
    shares: Mapping[int, float] | None,
    settings: AdviceSettings = DEFAULT_ADVICE_SETTINGS,
    chip: Chip = Chip.NONE,
) -> CaptainAdvice:
    """``candidates``: at least one Footballer. ``shares``: the captain share by Footballer ID
    that breaks ties (a Footballer not in it was captained by nobody), or ``None`` if there are
    no current figures."""
    by_xp = sorted(candidates, key=lambda c: (-c.xp, c.footballer_id))
    floor = by_xp[0].xp - settings.tie_band - ROUNDING
    tied = [c for c in by_xp if c.xp >= floor]
    tie_break = None
    if len(tied) > 1:
        if shares is None:
            tie_break = TieBreak.NO_SHARES
        else:
            # Stable: equal shares stay in xP order.
            tied.sort(key=lambda c: -shares.get(c.footballer_id, 0.0))
            first, second = (shares.get(c.footballer_id, 0.0) for c in tied[:2])
            tie_break = TieBreak.SHARE if first > second else TieBreak.LEVEL_SHARES
    ranked = [*tied, *by_xp[len(tied) :]]
    return CaptainAdvice(
        options=tuple(ranked[:TOP_OPTIONS]),
        tied=tuple(tied) if tie_break else (),
        tie_break=tie_break,
        vice=vice_captain(candidates, ranked[0], settings),
        chip=chip,
    )


def vice_captain(
    candidates: Sequence[Outlook],
    captain: Outlook,
    settings: AdviceSettings = DEFAULT_ADVICE_SETTINGS,
) -> Outlook | None:
    """``candidates``: the Squad. Where no XI can be picked from it (a position is unknown,
    or it isn't a Squad), its current starters are the starters."""
    best = best_xi(candidates)
    starters = [c for c in candidates if c.starter] if best is None else best[1]
    passing = [
        c
        for c in starters
        if c.footballer_id != captain.footballer_id
        and c.fixtures
        and c.start_probability >= settings.vice_start_probability_floor
        and not c.shares_a_match_with(captain)
    ]
    return min(passing, key=lambda c: (-c.xp, c.footballer_id), default=None)


def elite_cohort(overall_rank: int | None) -> str:
    """The Elite cohort a Member is compared with: the top 10k for a Member ranked in the top
    100k, otherwise (or with no rank yet) the top 100k."""
    if overall_rank is not None and overall_rank <= _COMPARED_WITH_TOP_10K:
        return TOP_10K
    return TOP_100K
