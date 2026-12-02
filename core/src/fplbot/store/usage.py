"""Usage: what the bot can read about its Neon usage, and the Claude counters (ticket 55).

Claude: tokens per UK month (kept) and each Member's ``/why`` calls of the current UK day (Member
data: deleted with ``/leave`` and at rollover, and older days dropped as soon as a newer one is
counted). Nothing about what was asked or answered is stored.

Neon, without a Neon API key (ticket 23):

Storage: ``pg_database_size`` of the bot's own database, an ordinary SQL query. It is the logical
size, so it is a little below what Neon bills (Neon also counts history kept for restores), but
close enough for a 70% early warning. Compute hours are only in the Neon console and API (which
needs a key), so the bot does not read them; the runbook has a monthly check instead.
"""

from datetime import date

from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from fplbot.store.schema import ClaudeMonth, WhyCall


class DatabaseUsage:
    def __init__(self, engine: AsyncEngine, storage_limit_bytes: int) -> None:
        self._engine = engine
        self.storage_limit_bytes = storage_limit_bytes

    async def size_bytes(self) -> int:
        """The database's size; raises if the database cannot be reached."""
        async with self._engine.connect() as connection:
            size = await connection.scalar(text("SELECT pg_database_size(current_database())"))
        return int(size or 0)


class ClaudeUsageStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def add_tokens(
        self, season: str, month: str, input_tokens: int, output_tokens: int
    ) -> None:
        """Count one call's tokens in ``month`` ("2026-11")."""
        added = insert(ClaudeMonth).values(
            season=season, month=month, input_tokens=input_tokens, output_tokens=output_tokens
        )
        async with self._sessions.begin() as session:
            await session.execute(
                added.on_conflict_do_update(
                    index_elements=[ClaudeMonth.month],
                    set_={
                        "input_tokens": ClaudeMonth.input_tokens + added.excluded.input_tokens,
                        "output_tokens": ClaudeMonth.output_tokens + added.excluded.output_tokens,
                    },
                )
            )

    async def month_tokens(self, month: str) -> int:
        """Input and output tokens of ``month`` together."""
        async with self._sessions() as session:
            total = await session.scalar(
                select(ClaudeMonth.input_tokens + ClaudeMonth.output_tokens).where(
                    ClaudeMonth.month == month
                )
            )
            return int(total or 0)

    async def claim_why(self, member_number: int, season: str, day: date, cap: int) -> bool:
        """Count one ``/why`` call of the Member's on ``day``, unless ``cap`` are counted
        already; ``True`` if it was counted."""
        claim = insert(WhyCall).values(season=season, member_id=member_number, day=day, calls=1)
        async with self._sessions.begin() as session:
            await session.execute(delete(WhyCall).where(WhyCall.day < day))
            counted = await session.scalar(
                claim.on_conflict_do_update(
                    index_elements=[WhyCall.member_id, WhyCall.day],
                    set_={"calls": WhyCall.calls + 1},
                    where=WhyCall.calls < cap,
                ).returning(WhyCall.calls)
            )
        return counted is not None

    async def why_calls(self, day: date) -> int:
        """Every Member's ``/why`` calls counted on ``day``."""
        async with self._sessions() as session:
            total = await session.scalar(select(func.sum(WhyCall.calls)).where(WhyCall.day == day))
            return int(total or 0)
