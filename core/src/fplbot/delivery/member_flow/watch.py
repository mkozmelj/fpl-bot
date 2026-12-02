"""The Watch list (ticket 29): ``/watch``, ``/watch add <name>``, ``/watch remove <name>``, and
the Watch list line of ``/settings``. Rows are keyed on the Member number."""

import logging
from collections.abc import Sequence

from fplbot.clock import Clock
from fplbot.delivery import texts
from fplbot.delivery.member_flow.turn import Handlers, Step, Turn
from fplbot.sources.footballer_search import search
from fplbot.sources.fpl import FplError, FplFootballer, FplSource
from fplbot.store.members import MemberRecord
from fplbot.store.watch_list import Added, WatchListStore

log = logging.getLogger(__name__)

# An ambiguous name offers one button per match, up to this many.
_MAX_WATCH_CHOICES = 8


class WatchFlow:
    def __init__(self, *, watch_list: WatchListStore, fpl: FplSource, clock: Clock) -> None:
        self._watch_list = watch_list
        self._fpl = fpl
        self._clock = clock

    def handlers(self) -> Handlers:
        return Handlers(
            commands={"/watch": self._watch},
            button_steps={Step.WATCH_PICK: self._on_watch_pick},
        )

    async def settings_line(self, member: MemberRecord) -> str:
        """The Watch list as ``/settings`` shows it."""
        watched = await self._watch_list.footballer_ids(member.number, self._clock.now())
        names: list[str] | None = []
        if watched:
            footballers = await self._footballers()
            names = None if footballers is None else _names(watched, footballers)
        return texts.settings_watch_list(names, len(watched))

    async def _watch(self, turn: Turn, argument: str) -> None:
        action, _, typed = argument.partition(" ")
        action, typed = action.lower(), typed.strip()
        if not argument:
            await self._show_watch_list(turn)
        elif action == "add" and typed:
            await self._watch_add(turn, typed)
        elif action == "remove" and typed:
            await self._watch_remove(turn, typed)
        else:
            turn.say(texts.WATCH_USAGE)

    async def _show_watch_list(self, turn: Turn) -> None:
        watched = await self._watch_list.footballer_ids(turn.member.number, self._clock.now())
        if not watched:
            turn.say(texts.WATCH_EMPTY)
            return
        footballers = await self._footballers()
        if footballers is None:
            turn.say(texts.FPL_UNREACHABLE)
            return
        turn.say(
            texts.watch_list(
                [
                    texts.watch_line(f.web_name, f.club, f.position, f.now_cost)
                    for f in (footballers[i] for i in watched if i in footballers)
                ]
            )
        )

    async def _watch_add(self, turn: Turn, typed: str) -> None:
        footballers = await self._footballers()
        if footballers is None:
            turn.say(texts.FPL_UNREACHABLE)
            return
        matches = search(footballers.values(), typed)
        if not matches:
            turn.say(texts.watch_no_match(typed))
        elif len(matches) == 1:
            await self._add_to_watch_list(turn, matches[0])
        elif len(matches) > _MAX_WATCH_CHOICES:
            turn.say(texts.watch_too_many(len(matches), typed))
        else:
            turn.state.footballers = {str(f.id): f for f in matches}
            turn.ask(
                Step.WATCH_PICK,
                texts.watch_ambiguous(typed),
                [
                    [(key, texts.watch_choice(f.web_name, f.club, f.position))]
                    for key, f in turn.state.footballers.items()
                ],
            )

    async def _on_watch_pick(self, turn: Turn, choice: str) -> None:
        footballer = turn.state.footballers.get(choice)
        turn.state.footballers = {}
        if footballer is None:
            turn.say(texts.STALE_BUTTON)
            return
        await self._add_to_watch_list(turn, footballer)

    async def _add_to_watch_list(self, turn: Turn, footballer: FplFootballer) -> None:
        added = await self._watch_list.add(turn.member.number, footballer.id, self._clock.now())
        if added is Added.ALREADY_THERE:
            turn.say(texts.watch_already(footballer.web_name))
        elif added is Added.FULL:
            turn.say(texts.WATCH_FULL)
        else:
            log.info("member %d added a Footballer to their Watch list", turn.member.number)
            turn.say(
                texts.watch_added(
                    footballer.web_name, footballer.club, footballer.position, footballer.now_cost
                )
            )

    async def _watch_remove(self, turn: Turn, typed: str) -> None:
        now = self._clock.now()
        watched = await self._watch_list.footballer_ids(turn.member.number, now)
        if not watched:
            turn.say(texts.watch_not_there(typed))
            return
        footballers = await self._footballers()
        if footballers is None:
            turn.say(texts.FPL_UNREACHABLE)
            return
        matches = search((footballers[i] for i in watched if i in footballers), typed)
        if not matches:
            turn.say(texts.watch_not_there(typed))
            return
        await self._watch_list.remove(turn.member.number, matches[0].id, now)
        log.info("member %d removed a Footballer from their Watch list", turn.member.number)
        turn.say(texts.watch_removed(matches[0].web_name))

    async def _footballers(self) -> dict[int, FplFootballer] | None:
        """This season's Footballers by id, from ``bootstrap-static``; ``None`` if FPL can't be
        reached or answers something unusable."""
        try:
            reference = await self._fpl.reference()
        except FplError:
            return None
        return {f.id: f for f in reference.footballers}


def _names(ids: Sequence[int], footballers: dict[int, FplFootballer]) -> list[str]:
    return [footballers[i].web_name for i in ids if i in footballers]
