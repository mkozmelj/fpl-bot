"""``FplSource``: FPL data for the rest of the bot.

A missing resource (404) is ``None``; FPL being unavailable is an ``FplError`` whose ``code`` is a
short fixed string the job runner reports to the owner. ``bootstrap-static`` is held in memory
only, shared by every view of the source.
"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from fplbot.sources.fpl.client import (
    FplBadData,
    FplError,
    FplUnexpectedStatus,
    PoliteFplClient,
)
from fplbot.sources.fpl.data import (
    FplEntry,
    FplFixture,
    FplH2hMatch,
    FplHistory,
    FplLiveFootballer,
    FplPastSeason,
    FplPicks,
    FplReference,
    FplStandings,
    LeagueKind,
    Lookup,
)
from fplbot.sources.fpl.parse import (
    entry_in,
    fixtures_in,
    h2h_matches_in,
    history_in,
    history_past_in,
    live_in,
    picks_in,
    reference_in,
    standings_in,
)
from fplbot.sources.limiter import Priority

BOOTSTRAP_MAX_AGE = timedelta(minutes=15)


class NewSeasonWaiting(FplError):
    """``bootstrap-static`` already shows a new season that the owner has not rolled over to
    (ticket 40): its data must not be stored under the current season's key. Jobs pause (the
    runner does not report it as a failure); interactive lookups treat it as unavailable."""

    code = "NEW-SEASON"


# Sees every ``bootstrap-static`` before a caller gets it; may raise ``NewSeasonWaiting``.
type BootstrapCheck = Callable[[dict[str, Any]], Awaitable[None]]


@dataclass
class _Bootstrap:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    data: dict[str, Any] | None = None
    fetched_at: datetime | None = None
    check: BootstrapCheck | None = None


_BOOTSTRAP_REQUIRED = ("events", "teams", "elements", "element_types")


class FplSource:
    """FPL data for one kind of caller. ``with_priority`` gives a view for another kind; all
    views share the client (and so the rate limit) and the in-memory ``bootstrap-static``."""

    def __init__(
        self,
        client: PoliteFplClient,
        priority: Priority = Priority.ROUTINE,
        *,
        _bootstrap: _Bootstrap | None = None,
    ) -> None:
        self._client = client
        self._priority = priority
        self._bootstrap = _bootstrap or _Bootstrap()

    def with_priority(self, priority: Priority) -> FplSource:
        return FplSource(self._client, priority, _bootstrap=self._bootstrap)

    def check_bootstrap_with(self, check: BootstrapCheck) -> None:
        """Pass every ``bootstrap-static`` (fresh or from memory) through ``check`` before any
        view's caller gets it (ticket 40: the season guard)."""
        self._bootstrap.check = check

    async def get_json(self, path: str) -> Any | None:
        """Decoded JSON for ``path``; ``None`` when FPL has no such resource (404)."""
        response = await self._client.get(path, self._priority)
        if response is None:
            return None
        try:
            return response.json()
        except ValueError:
            raise FplBadData(response.status) from None

    async def bootstrap_static(self, max_age: timedelta = BOOTSTRAP_MAX_AGE) -> dict[str, Any]:
        """``bootstrap-static``, refetched when the copy in memory is older than ``max_age``
        (pass ``timedelta(0)`` to force a fetch). Held in memory only, never stored."""
        cache = self._bootstrap
        async with cache.lock:
            now = self._client.clock.now()
            if cache.data is not None and cache.fetched_at and now - cache.fetched_at < max_age:
                bootstrap = cache.data
            else:
                bootstrap = await self._fetch_bootstrap()
                cache.data, cache.fetched_at = bootstrap, now
        return await self._checked(bootstrap)

    async def _fetch_bootstrap(self) -> dict[str, Any]:
        data = await self.get_json("bootstrap-static/")
        if not isinstance(data, dict) or any(
            not isinstance(data.get(key), list)  # pyright: ignore[reportUnknownMemberType]
            for key in _BOOTSTRAP_REQUIRED
        ):
            raise FplBadData(200)
        return data  # pyright: ignore[reportUnknownVariableType]

    async def _checked(self, bootstrap: dict[str, Any]) -> dict[str, Any]:
        if self._bootstrap.check is not None:
            await self._bootstrap.check(bootstrap)
        return bootstrap

    async def reference(self, max_age: timedelta = BOOTSTRAP_MAX_AGE) -> FplReference:
        """Gameweeks, clubs and Footballers from the in-memory ``bootstrap-static``."""
        return reference_in(await self.bootstrap_static(max_age))

    async def fixtures(self) -> tuple[FplFixture, ...]:
        """Every fixture of the season (``fixtures/``)."""
        data = await self.get_json("fixtures/")
        if data is None:
            raise FplUnexpectedStatus(404)
        return fixtures_in(data)

    async def history(self, entry_id: int) -> FplHistory | None:
        """A team's season so far (``entry/{id}/history/``); ``None`` if there is no such team."""
        data = await self.get_json(f"entry/{entry_id}/history/")
        return None if data is None else history_in(data)

    async def picks(self, entry_id: int, gameweek: int) -> FplPicks | None:
        """A team's Squad for a Gameweek whose deadline has passed. ``None`` when FPL hides or
        has no picks for it (404: the upcoming Gameweek, or before the team existed)."""
        data = await self.get_json(f"entry/{entry_id}/event/{gameweek}/picks/")
        return None if data is None else picks_in(gameweek, data)

    async def live(self, gameweek: int) -> tuple[FplLiveFootballer, ...] | None:
        """Every Footballer's stats in a Gameweek (``event/{gw}/live/``); ``None`` on 404."""
        data = await self.get_json(f"event/{gameweek}/live/")
        return None if data is None else live_in(data)

    async def past_seasons(self, footballer_id: int) -> tuple[FplPastSeason, ...] | None:
        """A Footballer's totals in earlier seasons (``element-summary/{id}/``
        ``history_past``); ``None`` on 404. The rest of the summary is not read."""
        data = await self.get_json(f"element-summary/{footballer_id}/")
        return None if data is None else history_past_in(data)

    async def team(self, entry_id: int) -> FplEntry | None:
        """An FPL team for jobs: ``None`` if there is no such team, ``FplError`` if FPL fails."""
        data = await self.get_json(f"entry/{entry_id}/")
        return None if data is None else entry_in(data)

    async def standings(
        self, kind: LeagueKind, league_id: int, page: int = 1
    ) -> FplStandings | None:
        """One page (50 rows) of a Mini-league's table; ``None`` if FPL has no such league."""
        path = f"leagues-{kind}/{league_id}/standings/"
        if page > 1:
            path += f"?page_standings={page}"
        data = await self.get_json(path)
        return None if data is None else standings_in(page, data)

    async def h2h_matches(
        self, league_id: int, gameweek: int, entry_id: int
    ) -> tuple[FplH2hMatch, ...] | None:
        """A head-to-head league's matches of ``entry_id`` in ``gameweek``; ``None`` on 404."""
        path = f"leagues-h2h-matches/league/{league_id}/?event={gameweek}&entry={entry_id}&page=1"
        data = await self.get_json(path)
        return None if data is None else h2h_matches_in(data)

    async def entry(self, entry_id: int) -> FplEntry | Lookup:
        """An FPL team. Fail-soft for interactive callers: FPL failing is
        ``Lookup.UNAVAILABLE`` rather than an ``FplError``."""
        try:
            data = await self.get_json(f"entry/{entry_id}/")
            return Lookup.NOT_FOUND if data is None else entry_in(data)
        except FplError:  # FPL failing, or an answer of the wrong shape (FplBadData)
            return Lookup.UNAVAILABLE
