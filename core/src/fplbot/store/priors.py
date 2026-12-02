"""Prior-season totals (ticket 45): each Footballer's previous season, the xP model's
early-season priors. Kept across seasons, not Member data.

Rows are keyed by ``(season, code)``: ``season`` is the season the priors are FOR (the current
one), ``code`` FPL's stable Footballer code (element IDs are renumbered each season). Written
by ``jobs/priors.py``, one row per Footballer asked, so a stopped read resumes where it left
off; a Footballer FPL has no previous-season row for gets a row of NULLs.
"""

from dataclasses import asdict, dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from fplbot.sources.fpl import FplPastSeason
from fplbot.store.schema import Footballer, FootballerPrior


@dataclass(frozen=True)
class Prior:
    """A Footballer's totals over the previous season (``season``, e.g. ``"2025-26"``).
    Totals FPL left out are ``None``, never 0; ``defensive_contribution`` is a count of
    CBIT/CBIRT actions (FPL has it from 2025/26), not points."""

    season: str
    total_points: int | None
    minutes: int | None
    starts: int | None
    goals_scored: int | None
    assists: int | None
    clean_sheets: int | None
    goals_conceded: int | None
    saves: int | None
    bonus: int | None
    bps: int | None
    expected_goals: float | None
    expected_assists: float | None
    expected_goals_conceded: float | None
    defensive_contribution: int | None
    yellow_cards: int | None
    red_cards: int | None
    own_goals: int | None
    penalties_missed: int | None
    penalties_saved: int | None


_TOTALS = tuple(name for name in Prior.__dataclass_fields__ if name != "season")


def previous_season(season: str) -> str:
    """``"2026-27"`` -> ``"2025-26"``."""
    first = int(season[:4]) - 1
    return f"{first}-{(first + 1) % 100:02d}"


class PriorStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def has_footballers(self, season: str) -> bool:
        """Whether reference data for ``season`` is stored (so the read has its list)."""
        async with self._sessions() as session:
            found = await session.scalar(
                select(Footballer.id).where(Footballer.season == season).limit(1)
            )
            return found is not None

    async def missing(self, season: str) -> list[tuple[int, int]]:
        """``(footballer id, code)`` of every stored Footballer of ``season`` with a code but
        no prior row yet, by id."""
        async with self._sessions() as session:
            asked = select(FootballerPrior.code).where(FootballerPrior.season == season)
            rows = await session.execute(
                select(Footballer.id, Footballer.code)
                .where(
                    Footballer.season == season,
                    Footballer.code.is_not(None),
                    Footballer.code.not_in(asked),
                )
                .order_by(Footballer.id)
            )
            return [(footballer, code) for footballer, code in rows.tuples() if code is not None]

    async def save(
        self, season: str, code: int, past: FplPastSeason | None, fetched_at: datetime
    ) -> None:
        """Store ``code``'s prior for ``season``: ``past`` (the previous season's totals), or
        a row of NULLs when FPL has none. A second save for the same code changes nothing."""
        totals = {name: None for name in _TOTALS}
        if past is not None:
            totals = {name: value for name, value in asdict(past).items() if name in _TOTALS}
        async with self._sessions.begin() as session:
            await session.execute(
                insert(FootballerPrior)
                .values(
                    season=season,
                    code=code,
                    prior_season=None if past is None else past.season,
                    fetched_at=fetched_at,
                    **totals,
                )
                .on_conflict_do_nothing()
            )

    async def by_footballer(self, season: str) -> dict[int, Prior]:
        """The priors of ``season``'s Footballers that have one, by this season's Footballer
        ID (matched through ``code``). Footballers with no previous-season row are left out."""
        async with self._sessions() as session:
            rows = await session.execute(
                select(Footballer.id, FootballerPrior)
                .join(
                    FootballerPrior,
                    (FootballerPrior.season == Footballer.season)
                    & (FootballerPrior.code == Footballer.code),
                )
                .where(Footballer.season == season, FootballerPrior.prior_season.is_not(None))
                .order_by(Footballer.id)
            )
            return {
                footballer: Prior(
                    season=str(row.prior_season),
                    **{name: getattr(row, name) for name in _TOTALS},
                )
                for footballer, row in rows.tuples()
            }
