"""The live transports over httpx (FPL, football-data.co.uk). Politeness lives above them in
``PoliteClient``."""

from collections.abc import Mapping

import httpx

from fplbot.sources.polite import Response

FPL_API = "https://fantasy.premierleague.com/api/"
# The bare host: since Dec 2026 www.football-data.co.uk 302s here, and redirects are not followed.
FOOTBALL_DATA = "https://football-data.co.uk/"
TIMEOUT = httpx.Timeout(20.0, connect=10.0)


class HttpxTransport:
    def __init__(self, base_url: str = FPL_API) -> None:
        # No default headers of our own and no cookies: every header comes from the caller.
        self._client = httpx.AsyncClient(base_url=base_url, timeout=TIMEOUT, follow_redirects=False)

    async def get(self, path: str, headers: Mapping[str, str]) -> Response:
        try:
            response = await self._client.get(path.lstrip("/"), headers=dict(headers))
        except httpx.TransportError:
            return Response(0)
        self._client.cookies.clear()
        return Response(
            response.status_code,
            response.content,
            {key.lower(): value for key, value in response.headers.items()},
        )

    async def aclose(self) -> None:
        await self._client.aclose()
