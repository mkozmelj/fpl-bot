"""Team strength (ticket 46): rating runs, club ratings and per-fixture expected goals.

Only derived aggregates from the daily football-data.co.uk fetch: never a raw CSV row.
Additive only (ADR 0003): new tables.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "team_strength_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("season", sa.String(7), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("base", sa.Float(), nullable=False),
        sa.Column("home_advantage", sa.Float(), nullable=False),
        sa.Column("matches", sa.Integer(), nullable=False),
    )
    op.create_index("ix_team_strength_runs_season", "team_strength_runs", ["season", "id"])
    op.create_table(
        "team_ratings",
        sa.Column(
            "run_id",
            sa.Integer(),
            sa.ForeignKey("team_strength_runs.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("club_id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("season", sa.String(7), nullable=False),
        sa.Column("attack", sa.Float(), nullable=False),
        sa.Column("defence", sa.Float(), nullable=False),
    )
    op.create_table(
        "fixture_expected_goals",
        sa.Column(
            "run_id",
            sa.Integer(),
            sa.ForeignKey("team_strength_runs.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("fixture_id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("season", sa.String(7), nullable=False),
        sa.Column("home_expected_goals", sa.Float(), nullable=False),
        sa.Column("away_expected_goals", sa.Float(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("fixture_expected_goals")
    op.drop_table("team_ratings")
    op.drop_index("ix_team_strength_runs_season", table_name="team_strength_runs")
    op.drop_table("team_strength_runs")
