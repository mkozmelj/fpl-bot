"""The xP job's runs (ticket 49, Phase 2): both models' predictions per run.

Additive only (ADR 0003): three new tables, which the previous image never reads.

- ``xp_runs``: one row per run, one of them per season marked current.
- ``xp_footballers``: per run and Footballer, the decayed horizon sums and (deadline runs) FPL's
  ``ep_next``.
- ``xp_fixtures``: per run, Footballer and fixture, start probability, xMins, both models' xP
  and the Core's point components.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_FIXTURE_VALUES = (
    "start_probability",
    "xmins",
    "core_xp",
    "baseline_xp",
    "appearance",
    "goals",
    "assists",
    "clean_sheet",
    "goals_conceded",
    "saves",
    "bonus",
    "defensive_contribution",
    "cards",
)


def upgrade() -> None:
    op.create_table(
        "xp_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("season", sa.String(7), nullable=False),
        sa.Column("gameweek", sa.SmallInteger(), nullable=False),
        sa.Column("last_gameweek", sa.SmallInteger(), nullable=False),
        sa.Column("trigger", sa.String(8), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("model_in_use", sa.String(8), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False),
    )
    op.create_index("ix_xp_runs_season", "xp_runs", ["season", "id"])
    op.create_index(
        "ix_xp_runs_current",
        "xp_runs",
        ["season"],
        unique=True,
        postgresql_where=sa.text("is_current"),
    )
    op.create_table(
        "xp_footballers",
        sa.Column(
            "run_id",
            sa.Integer(),
            sa.ForeignKey("xp_runs.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("footballer_id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("season", sa.String(7), nullable=False),
        sa.Column("core_decayed", sa.REAL[float](), nullable=False),
        sa.Column("baseline_decayed", sa.REAL[float](), nullable=False),
        sa.Column("ep_next", sa.REAL[float](), nullable=True),
    )
    op.create_table(
        "xp_fixtures",
        sa.Column(
            "run_id",
            sa.Integer(),
            sa.ForeignKey("xp_runs.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("footballer_id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("fixture_id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("season", sa.String(7), nullable=False),
        sa.Column("gameweek", sa.SmallInteger(), nullable=False),
        *(sa.Column(name, sa.REAL[float](), nullable=False) for name in _FIXTURE_VALUES),
    )


def downgrade() -> None:
    op.drop_table("xp_fixtures")
    op.drop_table("xp_footballers")
    op.drop_index("ix_xp_runs_current", "xp_runs")
    op.drop_index("ix_xp_runs_season", "xp_runs")
    op.drop_table("xp_runs")
