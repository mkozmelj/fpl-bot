"""The FPL API adapter. Three layers, top to bottom:

- ``source.py``: ``FplSource`` turns responses into data for the rest of the bot. A missing
  resource (404) is ``None``; FPL being unavailable is an ``FplError``. ``bootstrap-static`` is
  held in memory only.
- ``client.py``: ``PoliteFplClient``, the one way to reach FPL (shared 1 req/s limiter, generic
  User-Agent, conditional requests, backoff, no retry on 403), above the ``FplTransport``
  boundary (``live.py`` for httpx, ``fake.py`` for recorded fixtures). The errors live here too.
- ``parse.py`` turns each endpoint's JSON into the types of ``data.py``.

Raw responses are never stored in the database; callers keep only what they need. Import from
``fplbot.sources.fpl``; the modules above are its layout, not its interface.
"""

from fplbot.sources.fpl.client import (
    FplBadData,
    FplBlocked,
    FplDown,
    FplError,
    FplResponse,
    FplTransport,
    FplUnexpectedStatus,
    FplUpdating,
    PoliteFplClient,
)
from fplbot.sources.fpl.data import (
    STANDINGS_PAGE_SIZE,
    FplClub,
    FplEntry,
    FplFixture,
    FplFootballer,
    FplGameweek,
    FplH2hMatch,
    FplHistory,
    FplHistoryGameweek,
    FplLeague,
    FplLiveFootballer,
    FplPastSeason,
    FplPick,
    FplPicks,
    FplReference,
    FplStanding,
    FplStandings,
    LeagueKind,
    Lookup,
    Position,
)
from fplbot.sources.fpl.parse import reference_in
from fplbot.sources.fpl.source import (
    BOOTSTRAP_MAX_AGE,
    BootstrapCheck,
    FplSource,
    NewSeasonWaiting,
)
from fplbot.sources.limiter import Priority

__all__ = [
    "BOOTSTRAP_MAX_AGE",
    "STANDINGS_PAGE_SIZE",
    "BootstrapCheck",
    "FplBadData",
    "FplBlocked",
    "FplClub",
    "FplDown",
    "FplEntry",
    "FplError",
    "FplFixture",
    "FplFootballer",
    "FplGameweek",
    "FplH2hMatch",
    "FplHistory",
    "FplHistoryGameweek",
    "FplLeague",
    "FplLiveFootballer",
    "FplPastSeason",
    "FplPick",
    "FplPicks",
    "FplReference",
    "FplResponse",
    "FplSource",
    "FplStanding",
    "FplStandings",
    "FplTransport",
    "FplUnexpectedStatus",
    "FplUpdating",
    "LeagueKind",
    "Lookup",
    "NewSeasonWaiting",
    "PoliteFplClient",
    "Position",
    "Priority",
    "reference_in",
]
