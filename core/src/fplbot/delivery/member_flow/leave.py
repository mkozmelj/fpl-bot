"""``/leave``: after a yes, the Member row is deleted, and every table holding the Member's data
(Squads, Watch list, ...) goes with it through ``ON DELETE CASCADE`` on ``members.id``."""

import logging
from collections.abc import Callable

from fplbot.delivery import texts
from fplbot.delivery.member_flow.turn import Handlers, SettingsChanged, Step, Turn
from fplbot.store.leagues import LeagueStore
from fplbot.store.members import MemberStore

log = logging.getLogger(__name__)


class LeaveFlow:
    def __init__(
        self,
        *,
        members: MemberStore,
        leagues: LeagueStore,
        on_settings_changed: SettingsChanged,
        forget_chat: Callable[[int], None],
    ) -> None:
        self._members = members
        self._leagues = leagues
        self._on_settings_changed = on_settings_changed
        self._forget_chat = forget_chat

    def handlers(self) -> Handlers:
        return Handlers(
            commands={"/leave": self._leave},
            button_steps={Step.CONFIRM_LEAVE: self._on_confirm_leave},
        )

    async def _leave(self, turn: Turn, argument: str) -> None:
        turn.ask(
            Step.CONFIRM_LEAVE,
            texts.ASK_LEAVE,
            [[("yes", texts.LEAVE_YES), ("no", texts.LEAVE_NO)]],
        )

    async def _on_confirm_leave(self, turn: Turn, choice: str) -> None:
        if choice != "yes":
            turn.say(texts.LEAVE_KEPT)
            return
        log.info("member %d left", turn.member.number)
        await self._members.delete(turn.member.chat_id)
        await self._leagues.forget_unfollowed()
        self._on_settings_changed()
        self._forget_chat(turn.member.chat_id)
        turn.say(texts.LEFT)
