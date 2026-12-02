"""The scriptable stand-in for Claude: records each request and answers as told.

``respond(...)`` queues answers, served in order, the last one repeating. An answer is the reply
text, a whole ``ClaudeReply`` (for token counts or a cut-off), a ``ClaudeApiError`` to raise, or
``Slow(seconds, text)``, which waits that long on the clock first. Nothing scripted: an error.
"""

from dataclasses import dataclass

from fplbot.clock import Clock
from fplbot.explain.api import ClaudeApiError, ClaudeReply, ClaudeRequest

# What a reply given as plain text costs.
INPUT_TOKENS = 500
OUTPUT_TOKENS = 100


@dataclass(frozen=True)
class Slow:
    seconds: float
    text: str


type FakeAnswer = str | ClaudeReply | ClaudeApiError | Slow


class FakeClaudeApi:
    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._script: list[FakeAnswer] = []
        self.requests: list[ClaudeRequest] = []

    def respond(self, *answers: FakeAnswer) -> None:
        """Replace the script."""
        self._script = list(answers)

    async def send(self, request: ClaudeRequest) -> ClaudeReply:
        self.requests.append(request)
        if not self._script:
            raise ClaudeApiError("unscripted")
        answer = self._script.pop(0) if len(self._script) > 1 else self._script[0]
        if isinstance(answer, ClaudeApiError):
            raise answer
        if isinstance(answer, Slow):
            await self._clock.sleep(answer.seconds)
            answer = answer.text
        if isinstance(answer, str):
            return ClaudeReply(answer, INPUT_TOKENS, OUTPUT_TOKENS)
        return answer

    async def aclose(self) -> None:
        pass
