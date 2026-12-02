"""The "scout" job's counts per Gameweek (ticket 56, Phase 2).

Additive only (ADR 0003): one new table, which the previous image never reads.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "scout_runs",
        sa.Column("season", sa.String(7), nullable=False),
        sa.Column("gameweek", sa.SmallInteger(), autoincrement=False, nullable=False),
        sa.Column("leftovers", sa.SmallInteger(), nullable=False),
        sa.Column("overrides", sa.SmallInteger(), nullable=False),
        sa.PrimaryKeyConstraint("season", "gameweek"),
    )


def downgrade() -> None:
    op.drop_table("scout_runs")
