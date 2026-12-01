"""A fake transport serving recorded fixtures, for tests and for running with zero keys.

Fixture layout mirrors the API path. For FPL (``FakeFplTransport``) ``bootstrap-static/`` is
served from ``<fixtures_dir>/bootstrap-static.json`` and ``entry/1001/event/11/picks/`` from
``<fixtures_dir>/entry/1001/event/11/picks.json``. For football-data.co.uk
(``FakeFootballDataTransport``) a path names its file: ``mmz4281/2627/E0.csv`` is served from
``<fixtures_dir>/mmz4281/2627/E0.csv``. A path with no fixture answers 404.

Awkward cases (403, 429, 503 "updating", a sequence of answers) are scripted per test with
``respond``. Fixtures must be small and synthetic: never commit real FPL or football-data.co.uk
data.
"""

from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from fplbot.clock import Clock, SystemClock
from fplbot.sources.polite import Response

_TEST_FIXTURES = Path(__file__).resolve().parents[3] / "tests" / "fixtures"
DEFAULT_FIXTURES_DIR = _TEST_FIXTURES / "fpl"
FOOTBALL_DATA_FIXTURES_DIR = _TEST_FIXTURES / "football-data"


@dataclass(frozen=True)
class FplRequest:
    """One request as it reached the transport: when, which path, which headers."""

    at: datetime
    path: str
    headers: Mapping[str, str]


class FakeTransport:
    def __init__(
        self,
        fixtures_dir: Path,
        clock: Clock | None = None,
        *,
        suffix: str = "",
        content_type: str = "application/octet-stream",
    ) -> None:
        self._fixtures_dir = fixtures_dir
        self._clock: Clock = clock or SystemClock()
        self._suffix = suffix
        self._content_type = content_type
        self._scripted: dict[str, deque[Response]] = {}
        self.requests: list[FplRequest] = []

    @property
    def requested_paths(self) -> list[str]:
        return [request.path for request in self.requests]

    def respond(self, path: str, *responses: Response) -> None:
        """Answer ``path`` with these responses in order; the last one repeats."""
        self._scripted[_normalise(path)] = deque(responses)

    async def get(self, path: str, headers: Mapping[str, str]) -> Response:
        key = _normalise(path)
        self.requests.append(FplRequest(self._clock.now(), key, dict(headers)))
        scripted = self._scripted.get(key)
        if scripted:
            return scripted.popleft() if len(scripted) > 1 else scripted[0]
        fixture = self._fixtures_dir / f"{key}{self._suffix}"
        if fixture.is_file():
            return Response(200, fixture.read_bytes(), {"content-type": self._content_type})
        return Response(404, b'{"detail":"Not found."}')


class FakeFplTransport(FakeTransport):
    def __init__(self, fixtures_dir: Path = DEFAULT_FIXTURES_DIR, clock: Clock | None = None):
        super().__init__(fixtures_dir, clock, suffix=".json", content_type="application/json")


class FakeFootballDataTransport(FakeTransport):
    def __init__(
        self, fixtures_dir: Path = FOOTBALL_DATA_FIXTURES_DIR, clock: Clock | None = None
    ) -> None:
        super().__init__(fixtures_dir, clock, content_type="text/csv")


def _normalise(path: str) -> str:
    return path.strip("/")
