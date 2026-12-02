"""A Member's own overlay on the shared xP (ticket 57): when their advice is asked for, the
Footballers their notes change are predicted again from a fresh snapshot, with the shared Scout
overrides followed by the notes'. Nothing is stored, and the shared job never sees a note.

Notes are Claude-derived, so there is no overlay while ``claude_overrides_live`` is off.
"""

import logging

from fplbot.delivery.xp import OwnXp
from fplbot.jobs.scout import Scout
from fplbot.jobs.xp_snapshot import SnapshotBuilder
from fplbot.prediction.baseline import baseline_xp
from fplbot.prediction.snapshot import Override
from fplbot.prediction.xp_model import core_xp
from fplbot.prediction.xp_table import ModelName
from fplbot.sources.fpl import FplError, FplSource
from fplbot.store.notes import NoteStore

log = logging.getLogger(__name__)


class NoteOverlay:
    def __init__(
        self, *, notes: NoteStore, scout: Scout, snapshots: SnapshotBuilder, fpl: FplSource
    ) -> None:
        self._notes = notes
        self._scout = scout
        self._snapshots = snapshots
        self._fpl = fpl

    async def own_xp(
        self, member_number: int, season: str, gameweek: int, model: ModelName
    ) -> OwnXp | None:
        """``model``'s xP of the Footballers the Member's ``gameweek`` notes change; ``None``
        when no note changes anyone."""
        if not self._scout.claude_live:
            return None
        overrides = tuple(
            Override(
                change.footballer_id,
                gameweek=gameweek,
                start_probability_change=change.start_probability_change,
                minutes_change=change.minutes_change,
            )
            for note in await self._notes.notes(member_number, season, gameweek)
            for change in note.changes
        )
        if not overrides:
            return None
        footballers = frozenset(o.footballer_id for o in overrides)
        try:
            snapshot = await self._snapshots.build(self._fpl, season, gameweek)
        except FplError as error:
            log.info("member %d's notes not applied: %s", member_number, error.code)
            return OwnXp(footballers, None)
        shared = await self._scout.overrides(snapshot)
        run = core_xp if model == "core" else baseline_xp
        return OwnXp(footballers, run(snapshot, (*shared.applied, *overrides)))
