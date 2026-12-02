"""``/note`` (ticket 57): team news a Member pastes, which affects only their own advice.

``/note <text>`` sends the text and the Footballers it may name to Claude (``explain/note.py``)
and stores what comes back as the Member's overlay for the next deadline's Gameweek, when it
expires. ``/note`` lists the notes. A note sent to Claude uses up one of ``NOTES_PER_GAMEWEEK``
whatever comes of it, so clearing gives none back.

``/note clear`` removes the Member's note text and overlay. It needs neither a key nor FPL, and
is not paused while a new season waits: removing his text always works (``PRIVACY.md``).

Notes are Claude-derived: until ``claude_overrides_live`` they change no advice, and the reply
says so. Applying them is ``jobs/member_xp.py``. Without an API key no note can be added or
listed. The text is never logged.
"""

import logging
from collections.abc import Sequence

from fplbot.clock import Clock
from fplbot.delivery import texts
from fplbot.delivery.advice_basis import local_deadline
from fplbot.delivery.gap_lines import name
from fplbot.explain.claude import Claude
from fplbot.explain.note import NoteCandidate, read_note
from fplbot.sources.footballer_search import mentioned
from fplbot.sources.fpl import FplError, FplSource
from fplbot.store.members import MemberRecord
from fplbot.store.notes import NoteChange, NoteStore
from fplbot.store.reference import GameweekInfo, ReferenceStore
from fplbot.store.seasons import season_of

log = logging.getLogger(__name__)

NOTE_MAX_LENGTH = 500
NOTES_PER_GAMEWEEK = 3
# The Footballers sent with one note, the best name matches first.
MAX_CANDIDATES = 30
# Changes listed per note, so that three notes stay within one Telegram message.
MAX_CHANGES_SHOWN = 8


class Notes:
    def __init__(
        self,
        *,
        clock: Clock,
        claude: Claude,
        store: NoteStore,
        fpl: FplSource,
        reference: ReferenceStore,
        live: bool,  # ``claude_overrides_live``
    ) -> None:
        self._clock = clock
        self._claude = claude
        self._store = store
        self._fpl = fpl
        self._reference = reference
        self._live = live

    async def reply(self, member: MemberRecord, argument: str) -> str:
        # Before anything that needs Claude or FPL: removing his text always works (PRIVACY.md).
        if argument.lower() == "clear":
            return await self._clear(member)
        if not self._claude.configured:
            return texts.NOTE_NOT_AVAILABLE
        await self._reference.ensure_loaded(self._fpl)
        now = self._clock.now()
        season = season_of(now)
        deadlines = await self._reference.deadlines(now)
        upcoming = deadlines.next
        if upcoming is None:
            return texts.ADVICE_SEASON_OVER if deadlines.last else texts.FPL_UNREACHABLE
        await self._store.drop_before(season, upcoming.id)
        if not argument:
            return await self._list(member, season, upcoming)
        return await self._add(member, season, upcoming, argument)

    async def _add(
        self, member: MemberRecord, season: str, upcoming: GameweekInfo, body: str
    ) -> str:
        if len(body) > NOTE_MAX_LENGTH:
            return texts.note_too_long(len(body), NOTE_MAX_LENGTH)
        used_up = texts.notes_used_up(NOTES_PER_GAMEWEEK, upcoming.id)
        if await self._store.used(member.number, season, upcoming.id) >= NOTES_PER_GAMEWEEK:
            return used_up
        try:
            footballers = (await self._fpl.reference()).footballers
        except FplError:
            return texts.FPL_UNREACHABLE
        candidates = [
            NoteCandidate(f.id, f.web_name, f.full_name, f.club)
            for f in mentioned(footballers, body)[:MAX_CANDIDATES]
        ]
        if not candidates:
            return texts.NOTE_NO_FOOTBALLER
        if not await self._claude.available():
            return texts.NOTE_NOT_NOW
        claimed = await self._store.claim(
            member.number, season, upcoming.id, self._clock.now(), NOTES_PER_GAMEWEEK
        )
        if claimed is None:
            return used_up
        suggestions = await read_note(self._claude, body, candidates)
        if suggestions is None:
            return texts.note_unreadable(claimed.used, NOTES_PER_GAMEWEEK)
        changes = [
            NoteChange(
                s.override.footballer_id,
                s.override.start_probability_change or 0.0,
                s.override.minutes_change or 0.0,
                s.confidence,
            )
            for s in suggestions
        ]
        changes = [c for c in changes if any(_shown(c))]
        if not await self._store.record(claimed.note_id, season, body, changes):
            return texts.NOTE_OVERTAKEN
        log.info(
            "member %d added a note: %d candidates, %d changes",
            member.number,
            len(candidates),
            len(changes),
        )
        names = {c.footballer_id: c.name for c in candidates}
        lines = [texts.note_added(upcoming.id, claimed.used, NOTES_PER_GAMEWEEK)]
        lines += _changes(changes, names)
        if not self._live:
            lines.append(texts.NOTE_TESTING)
        elif changes:
            lines.append(_live(member, upcoming))
        return "\n".join(lines)

    async def _list(self, member: MemberRecord, season: str, upcoming: GameweekInfo) -> str:
        notes = await self._store.notes(member.number, season, upcoming.id)
        if not notes:
            return texts.notes_none(upcoming.id, NOTE_MAX_LENGTH)
        names = await self._reference.footballer_names(
            season, {c.footballer_id for note in notes for c in note.changes}
        )
        lines = [texts.notes_header(upcoming.id)]
        for number, note in enumerate(notes, start=1):
            lines.append(f"{number}. {note.body}")
            lines += [f"   {line}" for line in _changes(note.changes, names)]
        lines.append(_live(member, upcoming) if self._live else texts.NOTE_TESTING)
        return "\n".join(lines)

    async def _clear(self, member: MemberRecord) -> str:
        await self._store.clear(member.number)
        log.info("member %d cleared their notes", member.number)
        if not self._claude.configured:
            return f"{texts.NOTES_REMOVED} {texts.NOTE_NOT_AVAILABLE}"
        now = self._clock.now()
        upcoming = (await self._reference.deadlines(now)).next
        if upcoming is None:
            return texts.NOTES_REMOVED
        used = await self._store.used(member.number, season_of(now), upcoming.id)
        return texts.notes_cleared(upcoming.id, used, NOTES_PER_GAMEWEEK)


def _shown(change: NoteChange) -> tuple[int, int]:
    """The change as replies show it: percentage points and whole minutes."""
    return round(change.start_probability_change * 100), round(change.minutes_change)


def _changes(changes: Sequence[NoteChange], names: dict[int, str]) -> list[str]:
    if not changes:
        return [texts.NOTE_NO_CHANGE]
    lines = [
        texts.note_change(name(names, c.footballer_id), *_shown(c), c.confidence)
        for c in changes[:MAX_CHANGES_SHOWN]
    ]
    if len(changes) > MAX_CHANGES_SHOWN:
        lines.append(texts.notes_more_changes(len(changes) - MAX_CHANGES_SHOWN))
    return lines


def _live(member: MemberRecord, upcoming: GameweekInfo) -> str:
    return texts.notes_live(upcoming.id, local_deadline(upcoming.deadline, member.timezone))
