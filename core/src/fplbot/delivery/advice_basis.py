"""What captain and bench advice stand on (tickets 51-53): the Member's Squad at the last
deadline, the current xP table of the model in use (with their ``/note`` overlay), and the
header both commands open with.

If the last deadline's Squad was a Free Hit, the Squad before it is used: that is the one the
team goes back to. ``AdviceBasisReader.read`` returns the basis, or the reply to send when there
is nothing to advise on yet.
"""

from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from fplbot.advice.outlook import Outlook, outlooks
from fplbot.clock import UK_ZONE, Clock
from fplbot.delivery import texts
from fplbot.delivery.xp import CurrentXp, XpReader
from fplbot.store.members import MemberRecord
from fplbot.store.reference import GameweekInfo, ReferenceStore
from fplbot.store.seasons import season_of
from fplbot.store.squads import Squad, SquadStore

FREE_HIT = "freehit"


@dataclass(frozen=True)
class AdviceBasis:
    season: str
    last: GameweekInfo  # the last deadline's Gameweek
    upcoming: GameweekInfo  # the next deadline's: the Gameweek advised on
    squad: Squad  # the Squad advised on; ``squad.gameweek`` is the deadline it was picked at
    free_hit: int | None  # the Gameweek of a Free Hit skipped over to reach ``squad``
    xp: CurrentXp  # covers ``upcoming``
    timezone: str | None

    @property
    def gameweek(self) -> int:
        return self.upcoming.id

    def outlooks(self) -> list[Outlook]:
        """The 15: the XI in FPL's order, then the bench in order."""
        squad = [(p, True) for p in self.squad.xi] + [(p, False) for p in self.squad.bench]
        return outlooks(
            self.xp.table, self.gameweek, ((p.footballer_id, p.position, xi) for p, xi in squad)
        )

    def names(self) -> dict[int, str]:
        return {p.footballer_id: p.name for p in (*self.squad.xi, *self.squad.bench)}

    def header(self, title: str) -> list[str]:
        """``title`` (e.g. "Captain") with the Gameweek, the Squad and the model in use, then
        what the Squad may be missing."""
        lines = [texts.advice_header(title, self.gameweek, self.squad.gameweek, self.xp.model)]
        if self.free_hit is not None:
            lines.append(texts.advice_free_hit(self.free_hit, self.squad.gameweek))
        local = local_deadline(self.upcoming.deadline, self.timezone)
        since = max(self.squad.gameweek, self.free_hit or 0)
        lines.append(texts.picks_hidden(self.gameweek, local, since))
        lines += texts.notes_in_advice(self.xp.notes_applied)
        return lines


def local_deadline(deadline: datetime, timezone: str | None) -> str:
    """A deadline as a Member reads it, e.g. "Sat 21 Nov 11:00"."""
    zone = ZoneInfo(timezone) if timezone else UK_ZONE
    return deadline.astimezone(zone).strftime("%a %d %b %H:%M")


class AdviceBasisReader:
    def __init__(
        self, *, clock: Clock, reference: ReferenceStore, squads: SquadStore, xp: XpReader
    ) -> None:
        self._clock = clock
        self._reference = reference
        self._squads = squads
        self._xp = xp

    async def read(self, member: MemberRecord) -> AdviceBasis | str:
        now = self._clock.now()
        season = season_of(now)
        deadlines = await self._reference.deadlines(now)
        if deadlines.last is None:
            return texts.NO_DEADLINE_YET
        if deadlines.next is None:
            return texts.ADVICE_SEASON_OVER
        squad = await self._squads.latest_squad(member.number, season, deadlines.last.id)
        free_hit = None
        while squad is not None and squad.chip == FREE_HIT:
            free_hit = free_hit or squad.gameweek
            squad = await self._squads.latest_squad(member.number, season, squad.gameweek - 1)
        if squad is None:
            return texts.advice_no_squad(deadlines.last.id, free_hit)
        xp = await self._xp.for_member(member.number, season, deadlines.next.id)
        if xp is None or not xp.covers(deadlines.next.id):
            return texts.advice_no_xp(deadlines.next.id)
        return AdviceBasis(
            season, deadlines.last, deadlines.next, squad, free_hit, xp, member.timezone
        )
