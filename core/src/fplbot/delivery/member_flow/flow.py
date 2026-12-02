"""``MemberFlow``: routes a Member's text and button presses to the part of the conversation
that answers them (ticket 28).

The state machine follows the pure bot module of the ticket 14 prototype:

- Setup (``join.py``) asks for whatever is still missing, in order. When nothing is missing a
  joining Member becomes active.
- Each chat has at most one open question (``Step``) and one live keyboard. Any ``/command``
  clears both. A joining Member who sends a command other than ``/start`` or ``/leave`` is
  re-asked the open setup question.
- A button press counts only if it comes from the chat's latest keyboard, and only once.
  Anything else is answered with ``STALE_BUTTON`` and changes nothing.

Open questions live in memory only: a restart forgets them (old buttons then read as stale,
and ``/start`` resumes setup from what is stored).

Adding to the conversation (later tickets): put a new concern in its own module with a class
whose ``handlers()`` returns its ``/commands`` and its ``Step`` handlers (``turn.Handlers``),
and add it to ``_parts`` below. Ask a question with ``turn.ask(step, text, rows_of_(choice,
label))`` and keep data needed to resolve a choice on ``ChatState`` (see ``leagues``). An advice
command that reads season data also goes in ``PAUSED_WHILE_NEW_SEASON_WAITS``.
"""

import logging
from collections.abc import Mapping

from fplbot.clock import Clock
from fplbot.delivery import texts
from fplbot.delivery.bench import Bench
from fplbot.delivery.captain import Captain
from fplbot.delivery.elite import EliteGaps
from fplbot.delivery.member_flow.join import JoinFlow
from fplbot.delivery.member_flow.leave import LeaveFlow
from fplbot.delivery.member_flow.settings import SettingsFlow
from fplbot.delivery.member_flow.turn import (
    ChatState,
    CommandHandler,
    GoalChanged,
    Handlers,
    NewSeasonWaiting,
    SettingsChanged,
    Step,
    StepHandler,
    TeamLinked,
    Turn,
)
from fplbot.delivery.member_flow.views import AdviceViews
from fplbot.delivery.member_flow.watch import WatchFlow
from fplbot.delivery.messages import Reply
from fplbot.delivery.notes import Notes
from fplbot.delivery.rivals import RivalGaps
from fplbot.delivery.why import Why
from fplbot.sources.fpl import FplSource
from fplbot.store.leagues import LeagueStore
from fplbot.store.members import MemberRecord, MemberStore
from fplbot.store.reference import ReferenceStore
from fplbot.store.squads import SquadStore
from fplbot.store.watch_list import WatchListStore

log = logging.getLogger(__name__)

# Commands a Member still in setup may use.
_SETUP_COMMANDS = ("/start", "/leave")
# Advice commands, paused while a new season waits for the owner's /rollover (ticket 40): they
# would read or store last season's data. Add new advice commands here.
PAUSED_WHILE_NEW_SEASON_WAITS = frozenset(
    {"/squad", "/league", "/rivals", "/gap", "/captain", "/bench", "/why", "/note", "/watch"}
)


class MemberFlow:
    def __init__(
        self,
        *,
        members: MemberStore,
        watch_list: WatchListStore,
        fpl: FplSource,
        clock: Clock,
        reference: ReferenceStore,
        squads: SquadStore,
        leagues: LeagueStore,
        rival_gaps: RivalGaps,
        elite_gaps: EliteGaps,
        captain: Captain,
        bench: Bench,
        why: Why,
        notes: Notes,
        on_team_linked: TeamLinked,
        on_settings_changed: SettingsChanged = lambda: None,
        on_goal_changed: GoalChanged = lambda: None,
        new_season_waiting: NewSeasonWaiting = lambda: None,
    ) -> None:
        self._new_season_waiting = new_season_waiting
        self._states: dict[int, ChatState] = {}
        self._join = JoinFlow(
            members=members,
            fpl=fpl,
            on_team_linked=on_team_linked,
            on_settings_changed=on_settings_changed,
            on_goal_changed=on_goal_changed,
        )
        watch = WatchFlow(watch_list=watch_list, fpl=fpl, clock=clock)
        parts = (
            Handlers(commands={"/help": self._help, "/cancel": self._cancel}),
            self._join.handlers(),
            SettingsFlow(
                members=members,
                clock=clock,
                join=self._join,
                watch=watch,
                on_settings_changed=on_settings_changed,
            ).handlers(),
            LeaveFlow(
                members=members,
                leagues=leagues,
                on_settings_changed=on_settings_changed,
                forget_chat=self.forget,
            ).handlers(),
            watch.handlers(),
            AdviceViews(
                fpl=fpl,
                clock=clock,
                reference=reference,
                squads=squads,
                leagues=leagues,
                rival_gaps=rival_gaps,
                elite_gaps=elite_gaps,
                captain=captain,
                bench=bench,
                why=why,
                notes=notes,
            ).handlers(),
        )
        self._commands: dict[str, CommandHandler] = {}
        self._text_steps: dict[Step, StepHandler] = {}
        self._button_steps: dict[Step, StepHandler] = {}
        for part in parts:
            _merge(self._commands, part.commands)
            _merge(self._text_steps, part.text_steps)
            _merge(self._button_steps, part.button_steps)

    async def begin(self, member: MemberRecord) -> list[Reply]:
        """Start setup for a Member who has just redeemed an invite."""
        turn = self._turn(member)
        await self._join.advance(turn)
        return turn.replies

    async def on_text(self, member: MemberRecord, command: str | None, text: str) -> list[Reply]:
        """``command`` is the lower-cased ``/command`` (``text`` then holds its argument), or
        ``None`` for plain text."""
        turn = self._turn(member)
        if command is not None:
            turn.state.clear()
            if member.joining and command not in _SETUP_COMMANDS:
                turn.say(texts.FINISH_SETUP_FIRST)
                await self._join.advance(turn)
            elif _paused(command, text) and self._new_season_waiting():
                turn.say(texts.NEW_SEASON_PAUSED)
            else:
                await self._commands.get(command, self._unknown_command)(turn, text)
            return turn.replies

        step = turn.state.step
        if step is None and member.joining and member.team_id is None:
            step = Step.TEAM_ID  # e.g. after a restart: setup always starts with the team ID
        handler = self._text_steps.get(step) if step else None
        if handler is not None:
            await handler(turn, text)
        elif step is None and member.joining:
            await self._join.advance(turn)
        else:
            turn.say(texts.NOT_UNDERSTOOD)
        return turn.replies

    async def on_press(self, member: MemberRecord, data: str) -> list[Reply]:
        turn = self._turn(member)
        state = turn.state
        token, _, choice = data.partition(":")
        handler = self._button_steps.get(state.step) if state.step else None
        if handler is None or state.keyboard is None or token != state.keyboard:
            log.info("member %d tapped an out-of-date button", member.number)
            return [Reply(texts.STALE_BUTTON)]
        state.step = None
        state.keyboard = None
        await handler(turn, choice)
        return turn.replies

    def ask_goal_again(self, member: MemberRecord, season: str) -> list[Reply]:
        """After a rollover (ticket 40): the Goal question of setup and ``/goal``, opened in the
        Member's chat as if they had sent ``/goal``."""
        turn = self._turn(member)
        turn.state.clear()
        self._join.ask_goal(turn, texts.reconfirm_goal(season))
        return turn.replies

    def forget(self, chat_id: int) -> None:
        self._states.pop(chat_id, None)

    def _turn(self, member: MemberRecord) -> Turn:
        return Turn(member, self._states.setdefault(member.chat_id, ChatState()))

    async def _help(self, turn: Turn, argument: str) -> None:
        turn.say(texts.help_text())

    async def _cancel(self, turn: Turn, argument: str) -> None:
        turn.say(texts.CANCELLED)

    async def _unknown_command(self, turn: Turn, argument: str) -> None:
        turn.say(texts.UNKNOWN_COMMAND)


def _paused(command: str, argument: str) -> bool:
    """Whether the command waits while a new season does. Removing note text never waits."""
    if command == "/note" and argument.lower() == "clear":
        return False
    return command in PAUSED_WHILE_NEW_SEASON_WAITS


def _merge[K, V](into: dict[K, V], part: Mapping[K, V]) -> None:
    if clash := into.keys() & part.keys():
        raise ValueError(f"handled twice: {sorted(map(str, clash))}")
    into.update(part)
