"""The join flow: setup asks for whatever is still missing, in order: team ID, Goal (and, for
Mini-league, the league), timezone. When nothing is missing a joining Member becomes active; an
active Member who re-answers a question (``/goal``, ``/tz``) gets the saved summary instead.

The Goal and timezone questions are shared with settings (``settings.py``).
"""

import logging
import re

from fplbot.delivery import texts
from fplbot.delivery.member_flow.turn import (
    GoalChanged,
    Handlers,
    SettingsChanged,
    Step,
    TeamLinked,
    Turn,
    hhmm,
)
from fplbot.delivery.timezones import BUTTON_ZONES, resolve_timezone
from fplbot.sources.fpl import FplEntry, FplSource, Lookup
from fplbot.store.members import Goal, GoalLeague, MemberRecord, MemberStore

log = logging.getLogger(__name__)

_TEAM_ID = re.compile(r"\d{1,9}")


class JoinFlow:
    def __init__(
        self,
        *,
        members: MemberStore,
        fpl: FplSource,
        on_team_linked: TeamLinked,
        on_settings_changed: SettingsChanged,
        on_goal_changed: GoalChanged,
    ) -> None:
        self._members = members
        self._fpl = fpl
        self._on_team_linked = on_team_linked
        self._on_settings_changed = on_settings_changed
        self._on_goal_changed = on_goal_changed

    def handlers(self) -> Handlers:
        return Handlers(
            commands={"/start": self._start},
            text_steps={
                Step.TEAM_ID: self._on_team_id,
                Step.TZ_TEXT: self._on_tz_text,
            },
            button_steps={
                Step.CONFIRM_TEAM: self._on_confirm_team,
                Step.GOAL: self._on_goal,
                Step.LEAGUE: self._on_league,
                Step.TZ: self._on_tz,
            },
        )

    async def advance(self, turn: Turn) -> None:
        """Ask the next missing setup question, or finish setup."""
        member = await self._members.get(turn.member.chat_id)
        if member is None:
            return
        turn.member = member
        if member.team_id is None:
            turn.ask(Step.TEAM_ID, texts.ASK_TEAM_ID)
        elif member.goal is None:
            self.ask_goal(turn)
        elif member.timezone is None:
            self.ask_tz(turn)
        elif member.joining:
            await self._members.activate(member.chat_id)
            self._on_settings_changed()
            log.info("member %d finished setup", member.number)
            turn.say(texts.all_set(member.team_name or "", summary(member)))
        else:
            turn.say(texts.saved(summary(member)))

    def ask_goal(self, turn: Turn, text: str = texts.ASK_GOAL) -> None:
        turn.ask(
            Step.GOAL,
            text,
            [[("overall", texts.GOAL_OVERALL), ("league", texts.GOAL_LEAGUE)]],
        )

    def ask_tz(self, turn: Turn) -> None:
        zones = [(f"tz:{zone}", zone) for zone in BUTTON_ZONES]
        turn.ask(
            Step.TZ,
            texts.ask_tz(hhmm(turn.member.alert_time)),
            [zones[:2], zones[2:], [("other", texts.TZ_OTHER)]],
        )

    async def _start(self, turn: Turn, argument: str) -> None:
        if turn.member.joining:
            await self.advance(turn)
        else:
            turn.say(texts.welcome_back(turn.member.team_name or ""))

    async def _on_team_id(self, turn: Turn, text: str) -> None:
        if not _TEAM_ID.fullmatch(text):
            turn.say(texts.NOT_A_TEAM_ID)
            return
        team_id = int(text)
        if await self._members.team_linked_elsewhere(team_id, turn.member.chat_id):
            log.info("member %d tried a team linked to another member", turn.member.number)
            turn.say(texts.TEAM_TAKEN)
            return
        entry = await self._fpl.entry(team_id)
        if entry is Lookup.NOT_FOUND:
            turn.say(texts.unknown_team(text))
        elif isinstance(entry, Lookup):
            turn.say(texts.FPL_UNREACHABLE)
        else:
            turn.state.team = entry
            turn.ask(
                Step.CONFIRM_TEAM,
                texts.confirm_team(entry.team_name, _manager(entry), entry.overall_rank),
                [[("yes", texts.CONFIRM_YES), ("no", texts.CONFIRM_NO)]],
            )

    async def _on_confirm_team(self, turn: Turn, choice: str) -> None:
        team, turn.state.team = turn.state.team, None
        if choice != "yes" or team is None:
            turn.ask(Step.TEAM_ID, texts.WRONG_TEAM)
            return
        if not await self._members.link_team(turn.member.chat_id, team.id, team.team_name):
            turn.say(texts.TEAM_TAKEN)
            turn.state.step = Step.TEAM_ID
            return
        log.info("member %d linked a team", turn.member.number)
        self._on_team_linked(turn.member.number, team.id)
        await self.advance(turn)

    async def _on_goal(self, turn: Turn, choice: str) -> None:
        if choice == "overall":
            await self._members.set_goal(turn.member.chat_id, Goal.OVERALL, None)
            self._on_goal_changed()
            await self.advance(turn)
            return
        if choice != "league":
            turn.say(texts.STALE_BUTTON)
            return
        team_id = turn.member.team_id
        entry = await self._fpl.entry(team_id) if team_id is not None else Lookup.NOT_FOUND
        if isinstance(entry, Lookup):
            turn.say(texts.FPL_UNREACHABLE)
            return
        if not entry.mini_leagues:
            await self._members.set_goal(turn.member.chat_id, Goal.OVERALL, None)
            self._on_goal_changed()
            turn.say(texts.NO_MINI_LEAGUE)
            await self.advance(turn)
            return
        turn.state.leagues = {f"{league.kind}:{league.id}": league for league in entry.mini_leagues}
        turn.ask(
            Step.LEAGUE,
            texts.ASK_LEAGUE,
            [[(key, league.name)] for key, league in turn.state.leagues.items()],
        )

    async def _on_league(self, turn: Turn, choice: str) -> None:
        league = turn.state.leagues.get(choice)
        turn.state.leagues = {}
        if league is None:
            turn.say(texts.STALE_BUTTON)
            return
        await self._members.set_goal(
            turn.member.chat_id, Goal.LEAGUE, GoalLeague(league.id, league.kind, league.name)
        )
        self._on_goal_changed()
        await self.advance(turn)

    async def _on_tz(self, turn: Turn, choice: str) -> None:
        if choice == "other":
            turn.ask(Step.TZ_TEXT, texts.ASK_TZ_TEXT)
            return
        zone = choice.removeprefix("tz:")
        if zone not in BUTTON_ZONES:
            turn.say(texts.STALE_BUTTON)
            return
        await self._members.set_timezone(turn.member.chat_id, zone)
        self._on_settings_changed()
        await self.advance(turn)

    async def _on_tz_text(self, turn: Turn, text: str) -> None:
        zone = resolve_timezone(text)
        if zone is None:
            turn.say(texts.unknown_timezone(text))
            return
        turn.state.step = None
        await self._members.set_timezone(turn.member.chat_id, zone)
        self._on_settings_changed()
        await self.advance(turn)


def summary(member: MemberRecord) -> str:
    """The Member's settings in one block: setup's last message, ``/settings`` and saves."""
    if member.goal is Goal.LEAGUE and member.league is not None:
        goal = texts.goal_league(member.league.name)
    else:
        goal = texts.GOAL_OVERALL
    return texts.summary(
        team=texts.team_with_id(member.team_name, member.team_id),
        goal=goal,
        timezone=member.timezone or texts.TIMEZONE_NOT_SET,
        alert_time=hhmm(member.alert_time),
    )


def _manager(entry: FplEntry) -> str:
    """ "Alex K." style: enough to recognise yourself, without echoing a full name."""
    initial = f" {entry.manager_last_name[0]}." if entry.manager_last_name else ""
    return f"{entry.manager_first_name}{initial}".strip() or texts.UNNAMED_MANAGER
