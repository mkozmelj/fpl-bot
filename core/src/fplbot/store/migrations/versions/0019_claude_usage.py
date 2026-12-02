"""Claude usage counters for ``/why`` (ticket 55, Phase 2).

Additive only (ADR 0003): two new tables, which the previous image never reads.

- ``claude_months``: input and output tokens per UK calendar month, for the monthly ceiling.
- ``why_calls``: each Member's ``/why`` calls of a UK day, for the daily cap. Deleted with the
  Member (cascade); older days are dropped as newer ones are counted.

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "claude_months",
        sa.Column("month", sa.String(7), nullable=False),
        sa.Column("season", sa.String(7), nullable=False),
        sa.Column("input_tokens", sa.BigInteger(), nullable=False),
        sa.Column("output_tokens", sa.BigInteger(), nullable=False),
        sa.PrimaryKeyConstraint("month"),
    )
    op.create_table(
        "why_calls",
        sa.Column("member_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("season", sa.String(7), nullable=False),
        sa.Column("calls", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["member_id"], ["members.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("member_id", "day"),
    )


def downgrade() -> None:
    op.drop_table("why_calls")
    op.drop_table("claude_months")
