"""Extra FPL fields and prior-season totals (ticket 45, Phase 2).

Additive only (ADR 0003): nullable columns, so the previous image keeps reading and writing
these tables, and rows written before them read as "not known" (NULL), never 0.

- ``footballers.code``: FPL's stable Footballer code (element IDs are renumbered each season).
- ``footballer_gameweek_stats``: defensive contribution, cards, own goals and penalties.
- ``footballer_news``: FPL's ``chance_of_playing_this_round`` and ``..._next_round``.
- ``footballer_priors``: each Footballer's previous-season ``history_past`` totals, by code.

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

_STATS_COLUMNS = (
    "defensive_contribution",
    "yellow_cards",
    "red_cards",
    "own_goals",
    "penalties_missed",
    "penalties_saved",
)
_NEWS_COLUMNS = ("chance_of_playing_this_round", "chance_of_playing_next_round")


def upgrade() -> None:
    op.add_column("footballers", sa.Column("code", sa.Integer(), nullable=True))
    for column in _STATS_COLUMNS:
        op.add_column(
            "footballer_gameweek_stats", sa.Column(column, sa.SmallInteger(), nullable=True)
        )
    for column in _NEWS_COLUMNS:
        op.add_column("footballer_news", sa.Column(column, sa.SmallInteger(), nullable=True))
    op.create_table(
        "footballer_priors",
        sa.Column("season", sa.String(7), primary_key=True),
        sa.Column("code", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("prior_season", sa.String(7), nullable=True),
        sa.Column("total_points", sa.SmallInteger(), nullable=True),
        sa.Column("minutes", sa.Integer(), nullable=True),
        sa.Column("starts", sa.SmallInteger(), nullable=True),
        sa.Column("goals_scored", sa.SmallInteger(), nullable=True),
        sa.Column("assists", sa.SmallInteger(), nullable=True),
        sa.Column("clean_sheets", sa.SmallInteger(), nullable=True),
        sa.Column("goals_conceded", sa.SmallInteger(), nullable=True),
        sa.Column("saves", sa.SmallInteger(), nullable=True),
        sa.Column("bonus", sa.SmallInteger(), nullable=True),
        sa.Column("bps", sa.SmallInteger(), nullable=True),
        sa.Column("expected_goals", sa.Float(), nullable=True),
        sa.Column("expected_assists", sa.Float(), nullable=True),
        sa.Column("expected_goals_conceded", sa.Float(), nullable=True),
        sa.Column("defensive_contribution", sa.SmallInteger(), nullable=True),
        sa.Column("yellow_cards", sa.SmallInteger(), nullable=True),
        sa.Column("red_cards", sa.SmallInteger(), nullable=True),
        sa.Column("own_goals", sa.SmallInteger(), nullable=True),
        sa.Column("penalties_missed", sa.SmallInteger(), nullable=True),
        sa.Column("penalties_saved", sa.SmallInteger(), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("footballer_priors")
    for column in reversed(_NEWS_COLUMNS):
        op.drop_column("footballer_news", column)
    for column in reversed(_STATS_COLUMNS):
        op.drop_column("footballer_gameweek_stats", column)
    op.drop_column("footballers", "code")
