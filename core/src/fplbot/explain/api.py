"""The boundary to Claude: one request in, one reply out. ``live.py`` implements it with the
Anthropic SDK, ``fake.py`` for tests. Callers use ``claude.Claude``, never this directly."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

# A JSON Schema for a strict (structured) answer.
type JsonSchema = Mapping[str, Any]


@dataclass(frozen=True)
class ClaudeRequest:
    prompt: str  # the one user turn: the task and its data
    max_tokens: int  # of output, thinking included
    schema: JsonSchema | None = None  # set: the answer must be JSON of this shape


@dataclass(frozen=True)
class ClaudeReply:
    text: str
    input_tokens: int
    output_tokens: int
    complete: bool = True  # False: cut off or refused, so the text is not to be used


class ClaudeApiError(Exception):
    """The call gave no reply. ``code`` is short and safe to log (e.g. ``"http-429"``)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class ClaudeApi(Protocol):
    async def send(self, request: ClaudeRequest) -> ClaudeReply:
        """One call, never retried. Raises ``ClaudeApiError``."""
        ...

    async def aclose(self) -> None: ...
