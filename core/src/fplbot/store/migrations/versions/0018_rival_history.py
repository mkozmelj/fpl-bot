"""Rival history for the Mini-league captain (ticket 52, Phase 2).

Additive only (ADR 0003): one new table, which the previous image never reads.

- ``rival_gameweeks``: net points per final Gameweek of the Rivals directly above and below a
  Member whose Goal is Mini-league. Public data about a team ID; kept for the season.

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "rival_gameweeks",
        sa.Column("season", sa.String(7), nullable=False),
        sa.Column("entry_id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("gameweek", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("points", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("season", "entry_id", "gameweek"),
    )


def downgrade() -> None:
    op.drop_table("rival_gameweeks")
