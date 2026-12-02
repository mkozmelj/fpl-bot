"""The captain picks the owner compares for a Gameweek (ticket 58): pure, and built from public
figures and the bot's own predictions only. No Member's Squad or choice is involved.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from fplbot.advice.captain import captain_advice
from fplbot.advice.outlook import Outlook


@dataclass(frozen=True)
class CaptainPicks:
    """Footballer IDs; None where there is nothing to pick from."""

    bot: int  # the Overall rank advice with every Footballer as a candidate
    top_xp: int
    most_captained: int | None  # by all of FPL
    ep_next: int | None


def captain_picks(
    candidates: Sequence[Outlook],
    elite_shares: Mapping[int, float] | None,
    ep_next: Mapping[int, float],
    most_captained: int | None,
) -> CaptainPicks:
    """``candidates``: every Footballer, in the Gameweek. ``elite_shares``: the captain shares
    that would have broken a tie at the deadline, if there were any."""
    top = min(candidates, key=lambda c: (-c.xp, c.footballer_id))
    return CaptainPicks(
        bot=captain_advice(candidates, elite_shares).captain.footballer_id,
        top_xp=top.footballer_id,
        most_captained=most_captained,
        ep_next=min(ep_next, key=lambda f: (-ep_next[f], f), default=None),
    )
