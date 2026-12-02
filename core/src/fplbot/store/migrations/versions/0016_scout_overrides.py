"""Scout overrides and the shadow comparison (ticket 54, Phase 2).

Additive only (ADR 0003): two new tables, which the previous image never reads.

- ``scout_overrides``: per season, Gameweek, Footballer and source (regex or Claude).
- ``scout_shadow``: per season, Gameweek and Footballer, xMins and xP three ways and, once the
  Gameweek is final, the actual minutes and points.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CHANGES = (
    "availability",
    "start_probability",
    "minutes_if_started",
    "start_probability_change",
    "minutes_change",
)
_SHADOWED = ("xmins_none", "xmins_regex", "xmins_claude", "xp_none", "xp_regex", "xp_claude")


def upgrade() -> None:
    op.create_table(
        "scout_overrides",
        sa.Column("season", sa.String(7), primary_key=True),
        sa.Column("gameweek", sa.SmallInteger(), primary_key=True, autoincrement=False),
        sa.Column("footballer_id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("source", sa.String(8), primary_key=True),
        *(sa.Column(name, sa.Float(), nullable=True) for name in _CHANGES),
        sa.Column("confidence", sa.String(8), nullable=True),
    )
    op.create_table(
        "scout_shadow",
        sa.Column("season", sa.String(7), primary_key=True),
        sa.Column("gameweek", sa.SmallInteger(), primary_key=True, autoincrement=False),
        sa.Column("footballer_id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("model", sa.String(8), nullable=False),
        *(sa.Column(name, sa.REAL[float](), nullable=False) for name in _SHADOWED),
        sa.Column("actual_minutes", sa.SmallInteger(), nullable=True),
        sa.Column("actual_points", sa.SmallInteger(), nullable=True),
        sa.Column("scored_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("scout_shadow")
    op.drop_table("scout_overrides")
