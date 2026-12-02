"""``Claude``: what the rest of the bot calls. Every guardrail on a call lives here.

``text`` and ``structured`` return ``None`` whenever there is nothing usable, and the caller
falls back without being able to say why: no API key, the month's token ceiling reached, an API
error (the Console spend limit included), no reply within ``CALL_TIMEOUT_SECONDS``, a cut-off
or refused reply, or JSON that doesn't match its schema. A call is never retried.

Tokens are counted per UK calendar month. Once the month's total reaches the ceiling Claude is
off until the next month, and the owner gets one DM (an owner notice, so a restart doesn't repeat
it). Calls may overlap, so each one in flight is held against the month at the most it could use;
while those could reach the ceiling no further call is made, and the ceiling is passed by at
most one call, as if they came one at a time. Only counts, token totals and short codes are logged.
"""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from fplbot.clock import UK_ZONE, Clock
from fplbot.explain.api import ClaudeApi, ClaudeApiError, ClaudeReply, ClaudeRequest, JsonSchema
from fplbot.explain.schema import conforms
from fplbot.store.owner_notices import OwnerNotices
from fplbot.store.seasons import season_of
from fplbot.store.usage import ClaudeUsageStore

log = logging.getLogger(__name__)

CALL_TIMEOUT_SECONDS = 20.0
# Output tokens a call may use, thinking included.
MAX_TOKENS = 4000

# Tells the owner the month's ceiling is reached, with (tokens used, ceiling).
type TellCeiling = Callable[[int, int], Awaitable[None]]


@dataclass(frozen=True)
class MonthUsage:
    tokens: int
    ceiling: int

    @property
    def exhausted(self) -> bool:
        return self.tokens >= self.ceiling


class Claude:
    def __init__(
        self,
        api: ClaudeApi | None,  # None: no API key, so Claude is off
        *,
        usage: ClaudeUsageStore,
        notices: OwnerNotices,
        tell_owner: TellCeiling,
        clock: Clock,
        monthly_token_ceiling: int,
    ) -> None:
        self._api = api
        self._usage = usage
        self._notices = notices
        self._tell_owner = tell_owner
        self._clock = clock
        self._ceiling = monthly_token_ceiling
        self._held = 0  # tokens the calls awaiting an answer may use
        self._books = asyncio.Lock()  # over reading and changing the month's total and ``_held``

    @property
    def configured(self) -> bool:
        return self._api is not None

    async def month_usage(self) -> MonthUsage:
        return MonthUsage(await self._usage.month_tokens(self._month()), self._ceiling)

    async def available(self) -> bool:
        """Whether a call would be made now: there is a key and the month has tokens left,
        the calls in flight counted."""
        return self._api is not None and await self._admit(0)

    async def text(self, prompt: str, *, max_tokens: int = MAX_TOKENS) -> str | None:
        """Claude's prose answer to ``prompt``, or ``None``."""
        return await self._ask(ClaudeRequest(prompt, max_tokens))

    async def structured(
        self, prompt: str, schema: JsonSchema, *, max_tokens: int = MAX_TOKENS
    ) -> object | None:
        """Claude's answer to ``prompt`` as JSON matching ``schema`` (see ``schema.py``), or
        ``None``. Checks beyond the schema (e.g. which IDs are allowed) are the caller's."""
        answer = await self._ask(ClaudeRequest(prompt, max_tokens, schema))
        if answer is None:
            return None
        try:
            value: object = json.loads(answer)
        except ValueError:
            pass
        else:
            if conforms(value, schema):
                return value
        log.info("claude answer dropped: not the JSON asked for")
        return None

    async def _ask(self, request: ClaudeRequest) -> str | None:
        held = _at_most(request)
        if self._api is None or not await self._admit(held):
            return None
        try:
            try:
                reply = await self._within_timeout(self._api, request)
            except ClaudeApiError as error:
                log.warning("claude call failed: %s", error.code)
                return None
            except Exception as error:  # whatever it is, the caller has a fallback
                log.error("claude call failed: %s", type(error).__name__)
                return None
            log.info(
                "claude call: %d input, %d output tokens", reply.input_tokens, reply.output_tokens
            )
            async with self._books:  # counted and no longer held, in one step
                await self._usage.add_tokens(
                    season_of(self._clock.now()),
                    self._month(),
                    reply.input_tokens,
                    reply.output_tokens,
                )
                self._held -= held
                held = 0
        finally:
            self._held -= held
        used = await self.month_usage()
        if used.exhausted:
            await self._ceiling_reached(used)
        if not reply.complete:
            log.info("claude answer dropped: incomplete")
            return None
        return reply.text.strip() or None

    async def _admit(self, tokens: int) -> bool:
        """Whether the month has room for another call; if so, hold ``tokens`` for it."""
        async with self._books:
            month = await self.month_usage()
            room = month.tokens + self._held < month.ceiling
            if room:
                self._held += tokens
        if month.exhausted:
            await self._ceiling_reached(month)
        elif not room:
            log.info("claude not called: the calls in flight may reach the month's ceiling")
        return room

    async def _within_timeout(self, api: ClaudeApi, request: ClaudeRequest) -> ClaudeReply:
        """The reply, unless it takes longer than ``CALL_TIMEOUT_SECONDS`` on the bot's clock."""
        call = asyncio.ensure_future(api.send(request))
        timer = asyncio.ensure_future(self._clock.sleep(CALL_TIMEOUT_SECONDS))
        try:
            await asyncio.wait({call, timer}, return_when=asyncio.FIRST_COMPLETED)
            if not call.done():
                raise ClaudeApiError("timeout")
            return call.result()
        finally:
            call.cancel()
            timer.cancel()
            await asyncio.gather(call, timer, return_exceptions=True)

    async def _ceiling_reached(self, month: MonthUsage) -> None:
        notice = f"claude-ceiling-{self._month()}"
        if not await self._notices.claim(notice, self._clock.now()):
            return
        log.info("owner told: claude monthly token ceiling reached (%d tokens)", month.tokens)
        try:
            await self._tell_owner(month.tokens, month.ceiling)
        except Exception as error:  # Telegram down: try again at the next call
            log.error("owner DM failed: %s", type(error).__name__)
            await self._notices.clear(notice)

    def _month(self) -> str:
        return self._clock.now().astimezone(UK_ZONE).strftime("%Y-%m")


def _at_most(request: ClaudeRequest) -> int:
    """More tokens than ``request`` can use: its output limit and a token per byte sent."""
    schema = "" if request.schema is None else json.dumps(request.schema)
    return request.max_tokens + len((request.prompt + schema).encode())
