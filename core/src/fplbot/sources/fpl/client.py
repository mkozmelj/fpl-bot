"""The polite client: the one way to reach FPL.

- ``PoliteFplClient``: the shared ``PoliteClient`` (``sources/polite.py``) with FPL's rules: one
  rate limiter for all FPL traffic (1 request a second, by ``Priority``), one generic browser
  User-Agent, conditional requests, backoff with jitter on 429/5xx honouring Retry-After (at
  most 5 tries), and no retry on 403 or "being updated".
- ``FplTransport`` is the raw "GET a path with these headers" boundary: ``HttpxTransport``
  (``live.py``) or ``FakeTransport`` (``fake.py``, recorded fixtures).
- ``FplError`` and its subclasses: why FPL could not give us the data.
"""

from collections.abc import Mapping

from fplbot.clock import Clock
from fplbot.sources.polite import (
    BACKOFF_BASE,
    BACKOFF_JITTER,
    CONDITIONAL_CACHE_SIZE,
    MAX_RETRY_AFTER,
    MAX_TRIES,
    REQUEST_INTERVAL,
    USER_AGENT,
    PoliteClient,
    Politeness,
    Response,
    SourceError,
    Transport,
)

__all__ = [
    "BACKOFF_BASE",
    "BACKOFF_JITTER",
    "CONDITIONAL_CACHE_SIZE",
    "MAX_RETRY_AFTER",
    "MAX_TRIES",
    "REQUEST_HEADERS",
    "REQUEST_INTERVAL",
    "USER_AGENT",
    "FplBadData",
    "FplBlocked",
    "FplDown",
    "FplError",
    "FplResponse",
    "FplTransport",
    "FplUnexpectedStatus",
    "FplUpdating",
    "PoliteFplClient",
]

# FPL answers and its transport are the generic ones.
FplResponse = Response
FplTransport = Transport


class FplError(SourceError):
    """FPL could not give us the data. ``code`` is the fixed code the owner is told."""

    code = "FPL-ERROR"


class FplBlocked(FplError):
    """403: FPL refused us. Never retried; the job pauses until its next run. Urgent: one 403
    tells the owner."""

    code = "FPL-403"
    urgent = True


class FplUpdating(FplError):
    """FPL answered "The game is being updated." Not retried here; callers decide to wait."""

    code = "FPL-UPDATING"


class FplDown(FplError):
    """429, 5xx or no answer, still failing after ``MAX_TRIES`` tries."""

    code = "FPL-DOWN"


class FplUnexpectedStatus(FplError):
    """An answer that is none of the above (e.g. 400, 401)."""

    code = "FPL-HTTP"


class FplBadData(FplError):
    """A 200 whose body is not the JSON we need (HTML, or required fields missing)."""

    code = "FPL-BAD-DATA"


FPL_POLITENESS = Politeness(
    accept="application/json, text/plain, */*",
    blocked=FplBlocked,
    down=FplDown,
    unexpected=FplUnexpectedStatus,
    updating=FplUpdating,
)
REQUEST_HEADERS: Mapping[str, str] = FPL_POLITENESS.headers


class PoliteFplClient(PoliteClient):
    def __init__(self, transport: Transport, clock: Clock) -> None:
        super().__init__(transport, clock, FPL_POLITENESS)
