"""Which updates wait for which. Updates are taken one at a time; a reply that waits for Claude
(up to 20 seconds) is worked out alongside, so that it holds no other chat. One chat's updates
are still answered one at a time and in order: while a reply of its own is being worked out, its
next updates wait behind it. So a Member never races himself (his daily and per-Gameweek caps,
``/note clear`` or ``/leave`` behind a ``/note``).
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from functools import partial

log = logging.getLogger(__name__)

type Work = Callable[[], Awaitable[None]]  # handles one update, its replies included


class ReplyQueue:
    def __init__(self) -> None:
        self.running: set[asyncio.Task[None]] = set()  # replies being worked out alongside
        self._latest: dict[int, asyncio.Task[None]] = {}  # each such chat's last one

    async def handle(self, chat_id: int, work: Work, *, alongside: bool) -> None:
        """Do ``work`` now, returning when it is done; or, if it is to run ``alongside`` or the
        chat already has a reply on the way, start it behind that and return at once."""
        before = self._latest.get(chat_id)
        if before is None and not alongside:
            await work()
            return
        task = asyncio.create_task(self._after(before, work))
        self._latest[chat_id] = task
        self.running.add(task)
        task.add_done_callback(partial(self._finished, chat_id))

    async def close(self, grace_seconds: float) -> None:
        """Let the replies on the way finish, for ``grace_seconds`` of real time at most."""
        if not self.running:
            return
        _, unfinished = await asyncio.wait(self.running, timeout=grace_seconds)
        for task in unfinished:
            task.cancel()
        await asyncio.gather(*unfinished, return_exceptions=True)

    async def _after(self, before: asyncio.Task[None] | None, work: Work) -> None:
        if before is not None:
            await asyncio.wait([before])
        try:
            await work()
        except Exception as error:  # by type only: messages can carry chat IDs
            log.error("update handling failed: %s", type(error).__name__)

    def _finished(self, chat_id: int, task: asyncio.Task[None]) -> None:
        self.running.discard(task)
        if self._latest.get(chat_id) is task:
            del self._latest[chat_id]
