"""Member notes (ticket 57): Member data, deleted with ``/leave`` (cascade) and at rollover, and
part of the Member backup.

- ``member_notes``: one row per note a Member sent to Claude in a Gameweek (the next deadline's
  at the time), which is what the per-Gameweek limit counts. ``body`` is NULL when the note
  could not be read or the Member removed it.
- ``member_note_overrides``: a note's overlay, what Claude read in it for one Footballer.

A note counts for its own Gameweek only, so it expires at that deadline; rows of earlier
Gameweeks are dropped at the next ``/note``. Nothing here reaches the shared Scout tables.
"""

from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime

from sqlalchemy import ColumnElement, delete, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from fplbot.store.schema import MemberNote, MemberNoteOverride


@dataclass(frozen=True)
class NoteChange:
    footballer_id: int
    start_probability_change: float  # -1 to 1
    minutes_change: float  # in minutes if started
    confidence: str  # Claude's "low", "medium" or "high"


@dataclass(frozen=True)
class Note:
    body: str
    changes: tuple[NoteChange, ...]


@dataclass(frozen=True)
class Claimed:
    note_id: int
    used: int  # the Member's notes this Gameweek, this one included


class NoteStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def drop_before(self, season: str, gameweek: int) -> None:
        """Delete every Member's expired notes: those of Gameweeks before ``gameweek``."""
        async with self._sessions.begin() as session:
            await session.execute(
                delete(MemberNote).where(
                    MemberNote.season == season, MemberNote.gameweek < gameweek
                )
            )

    async def used(self, member_number: int, season: str, gameweek: int) -> int:
        """How many of ``gameweek``'s notes the Member has used."""
        async with self._sessions() as session:
            return await _used(session, member_number, season, gameweek)

    async def claim(
        self, member_number: int, season: str, gameweek: int, now: datetime, cap: int
    ) -> Claimed | None:
        """Use up one of the Member's ``cap`` notes of ``gameweek`` (``record`` then fills it
        in); ``None`` if all are used."""
        async with self._sessions.begin() as session:
            used = await _used(session, member_number, season, gameweek)
            if used >= cap:
                return None
            note = MemberNote(
                season=season, member_id=member_number, gameweek=gameweek, created_at=now
            )
            session.add(note)
            await session.flush()
            return Claimed(note.id, used + 1)

    async def record(
        self, note_id: int, season: str, body: str, changes: Sequence[NoteChange]
    ) -> bool:
        """Store a claimed note's text and overlay; ``False``, storing nothing, if the note was
        deleted since it was claimed (its Gameweek expired, or a rollover)."""
        async with self._sessions.begin() as session:
            stored = await session.scalar(
                update(MemberNote)
                .where(MemberNote.id == note_id)
                .values(body=body)
                .returning(MemberNote.id)
            )
            if stored is None:
                return False
            if changes:
                keys = {"season": season, "note_id": note_id}
                await session.execute(
                    insert(MemberNoteOverride), [keys | asdict(c) for c in changes]
                )
        return True

    async def notes(self, member_number: int, season: str, gameweek: int) -> list[Note]:
        """The Member's notes of ``gameweek`` that are still there, oldest first."""
        async with self._sessions() as session:
            stored = await session.execute(
                select(MemberNote.id, MemberNote.body)
                .where(*_of(member_number, season, gameweek), MemberNote.body.is_not(None))
                .order_by(MemberNote.id)
            )
            bodies = {note_id: body for note_id, body in stored.tuples() if body is not None}
            overrides = await session.scalars(
                select(MemberNoteOverride)
                .where(MemberNoteOverride.note_id.in_(bodies))
                .order_by(MemberNoteOverride.id)
            )
            changes: dict[int, list[NoteChange]] = {note_id: [] for note_id in bodies}
            for row in overrides:
                changes[row.note_id].append(
                    NoteChange(
                        row.footballer_id,
                        row.start_probability_change,
                        row.minutes_change,
                        row.confidence,
                    )
                )
        return [Note(body, tuple(changes[note_id])) for note_id, body in bodies.items()]

    async def clear(self, member_number: int) -> None:
        """Remove the text and overlay of every note of the Member's. They stay counted."""
        own = MemberNote.member_id == member_number
        async with self._sessions.begin() as session:
            await session.execute(
                delete(MemberNoteOverride).where(
                    MemberNoteOverride.note_id.in_(select(MemberNote.id).where(own))
                )
            )
            await session.execute(update(MemberNote).where(own).values(body=None))


def _of(member_number: int, season: str, gameweek: int) -> tuple[ColumnElement[bool], ...]:
    return (
        MemberNote.member_id == member_number,
        MemberNote.season == season,
        MemberNote.gameweek == gameweek,
    )


async def _used(session: AsyncSession, member_number: int, season: str, gameweek: int) -> int:
    count = await session.scalar(
        select(func.count()).select_from(MemberNote).where(*_of(member_number, season, gameweek))
    )
    return int(count or 0)
