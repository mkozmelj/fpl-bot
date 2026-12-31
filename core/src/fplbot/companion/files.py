"""What the companion keeps between runs, in one git-ignored directory: finished Gameweeks' stats
and last season's totals (they no longer change), and Elite figures (slow to sample). Elite
figures are aggregates only: no sampled manager is ever written.
"""

import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fplbot.store.elite import EliteFigures, FootballerShares

DEFAULT_DATA_DIR = Path(".fpl-companion")


class DataDir:
    def __init__(self, root: Path) -> None:
        self._root = root

    def read(self, name: str) -> bytes | None:
        path = self._root / name
        return path.read_bytes() if path.is_file() else None

    def write(self, name: str, body: bytes) -> None:
        path = self._root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(path.name + ".part")  # a stopped run leaves no half file
        partial.write_bytes(body)
        partial.replace(path)

    def elite(self, season: str, gameweek: int, cohort: str) -> EliteFigures | None:
        body = self.read(_elite_name(season, gameweek, cohort))
        if body is None:
            return None
        data: dict[str, Any] = json.loads(body)
        shares: dict[str, dict[str, float]] = data.pop("footballers")
        return EliteFigures(
            **data, footballers={int(f): FootballerShares(**s) for f, s in shares.items()}
        )

    def save_elite(self, season: str, figures: EliteFigures) -> None:
        name = _elite_name(season, figures.gameweek, figures.cohort)
        self.write(name, json.dumps(asdict(figures)).encode())


def _elite_name(season: str, gameweek: int, cohort: str) -> str:
    return f"{season}/elite/gw{gameweek}-{cohort}.json"
