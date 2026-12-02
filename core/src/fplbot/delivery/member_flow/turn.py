"""What every part of the Member conversation shares: the open question (``Step``), the chat's
in-memory state, one update's ``Turn``, and the ``Handlers`` a part registers with
``MemberFlow``."""

import secrets
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, time
from enum import StrEnum

from fplbot.delivery.messages import Button, Reply
from fplbot.sources.fpl import FplEntry, FplFootballer, FplLeague
from fplbot.store.members import MemberRecord


class Step(StrEnum):
    """The question a chat is waiting on."""

    TEAM_ID = "team_id"
    CONFIRM_TEAM = "confirm_team"
    GOAL = "goal"
    LEAGUE = "league"
    TZ = "tz"
    TZ_TEXT = "tz_text"
    CONFIRM_LEAVE = "confirm_leave"
    WATCH_PICK = "watch_pick"


@dataclass
class ChatState:
    step: Step | None = None
    # Random token of the chat's live keyboard; buttons carry it as "<token>:<choice>".
    keyboard: str | None = None
    # Pending data for the open question.
    team: FplEntry | None = None
    leagues: dict[str, FplLeague] = field(default_factory=dict[str, FplLeague])
    footballers: dict[str, FplFootballer] = field(default_factory=dict[str, FplFootballer])

    def clear(self) -> None:
        self.step = None
        self.keyboard = None
        self.team = None
        self.leagues = {}
        self.footballers = {}


@dataclass
class Turn:
    """One update's worth of conversation with one Member."""

    member: MemberRecord
    state: ChatState
    replies: list[Reply] = field(default_factory=list[Reply])

    def say(self, text: str) -> None:
        self.replies.append(Reply(text))

    def ask(self, step: Step, text: str, buttons: Sequence[Sequence[tuple[str, str]]] = ()) -> None:
        """Send ``text`` and wait for ``step``. ``buttons`` are rows of ``(choice, label)``;
        a new keyboard makes every earlier one stale."""
        self.state.step = step
        self.state.keyboard = secrets.token_hex(4) if buttons else None
        keyboard = tuple(
            tuple(Button(label, f"{self.state.keyboard}:{choice}") for choice, label in row)
            for row in buttons
        )
        self.replies.append(Reply(text, keyboard))


# A command gets the Turn and its argument; a step the typed text or the pressed choice.
type CommandHandler = Callable[[Turn, str], Awaitable[None]]
type StepHandler = Callable[[Turn, str], Awaitable[None]]
# Called with (Member number, team ID) once a Member has linked their team: starts the backfill.
type TeamLinked = Callable[[int, int], None]
# Called after a change that moves scheduled work (alert time, timezone, joining, leaving).
type SettingsChanged = Callable[[], None]
# Called after a Member's Goal is set or changed (during setup too): recomputes Followed leagues.
type GoalChanged = Callable[[], None]
# The new season waiting for the owner's /rollover, if any (ticket 40).
type NewSeasonWaiting = Callable[[], str | None]


@dataclass(frozen=True)
class Handlers:
    """What one part of the conversation answers: ``/commands``, and the open questions
    answered by typed text or by a button press."""

    commands: Mapping[str, CommandHandler] = field(default_factory=dict[str, CommandHandler])
    text_steps: Mapping[Step, StepHandler] = field(default_factory=dict[Step, StepHandler])
    button_steps: Mapping[Step, StepHandler] = field(default_factory=dict[Step, StepHandler])


def hhmm(moment: time | datetime) -> str:
    return moment.strftime("%H:%M")
