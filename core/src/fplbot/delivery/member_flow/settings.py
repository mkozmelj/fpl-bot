"""Settings: ``/settings`` shows them; ``/goal`` and ``/tz`` re-ask setup's questions;
``/time HH:MM`` sets the Price alert time."""

import re
from datetime import time
from zoneinfo import ZoneInfo

from fplbot.advice.alert_time import price_alert_send_time
from fplbot.clock import Clock
from fplbot.delivery import texts
from fplbot.delivery.member_flow.join import JoinFlow, summary
from fplbot.delivery.member_flow.turn import Handlers, SettingsChanged, Turn, hhmm
from fplbot.delivery.member_flow.watch import WatchFlow
from fplbot.store.members import MemberStore

_ALERT_TIME = re.compile(r"([01]?\d|2[0-3]):([0-5]\d)")


class SettingsFlow:
    def __init__(
        self,
        *,
        members: MemberStore,
        clock: Clock,
        join: JoinFlow,
        watch: WatchFlow,
        on_settings_changed: SettingsChanged,
    ) -> None:
        self._members = members
        self._clock = clock
        self._join = join
        self._watch = watch
        self._on_settings_changed = on_settings_changed

    def handlers(self) -> Handlers:
        return Handlers(
            commands={
                "/settings": self._settings,
                "/goal": self._goal,
                "/tz": self._tz,
                "/time": self._time,
            }
        )

    async def _settings(self, turn: Turn, argument: str) -> None:
        turn.say(f"{summary(turn.member)}\n{await self._watch.settings_line(turn.member)}")

    async def _goal(self, turn: Turn, argument: str) -> None:
        self._join.ask_goal(turn)

    async def _tz(self, turn: Turn, argument: str) -> None:
        self._join.ask_tz(turn)

    async def _time(self, turn: Turn, argument: str) -> None:
        match = _ALERT_TIME.fullmatch(argument)
        if match is None or turn.member.timezone is None:
            turn.say(texts.TIME_FORMAT)
            return
        chosen = time(int(match[1]), int(match[2]))
        await self._members.set_alert_time(turn.member.chat_id, chosen)
        self._on_settings_changed()
        zone_name = turn.member.timezone
        zone = ZoneInfo(zone_name)
        send = price_alert_send_time(chosen, zone, self._clock.now().astimezone(zone).date())
        if send.clamped:
            turn.say(
                texts.alert_time_clamped(
                    hhmm(chosen), zone_name, hhmm(send.at), hhmm(send.at.astimezone(zone))
                )
            )
        else:
            turn.say(texts.alert_time_set(hhmm(chosen), zone_name))
