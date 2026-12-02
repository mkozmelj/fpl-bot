"""FPL's most-captained Footballer per Gameweek, for the captain report (ticket 58, Phase 2).

Additive only (ADR 0003): one nullable column, which the previous image never reads or writes.

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("gameweeks", sa.Column("most_captained", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("gameweeks", "most_captained")
