"""Member notes and their overlays (ticket 57, Phase 2).

Additive only (ADR 0003): two new tables, which the previous image never reads. Both are Member
data: a note goes with its Member and an overlay with its note (cascade).

- ``member_notes``: one row per ``/note`` sent to Claude for a Gameweek; ``body`` is NULL once
  removed, or if it could not be read.
- ``member_note_overrides``: what Claude read in a note, one row per Footballer it changes.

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
    op.create_table(
        "member_notes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("season", sa.String(7), nullable=False),
        sa.Column("member_id", sa.Integer(), nullable=False),
        sa.Column("gameweek", sa.SmallInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("body", sa.String(500), nullable=True),
        sa.ForeignKeyConstraint(["member_id"], ["members.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_member_notes_member_id", "member_notes", ["member_id"])
    op.create_table(
        "member_note_overrides",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("season", sa.String(7), nullable=False),
        sa.Column("note_id", sa.Integer(), nullable=False),
        sa.Column("footballer_id", sa.Integer(), nullable=False),
        sa.Column("start_probability_change", sa.Float(), nullable=False),
        sa.Column("minutes_change", sa.Float(), nullable=False),
        sa.Column("confidence", sa.String(8), nullable=False),
        sa.ForeignKeyConstraint(["note_id"], ["member_notes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_member_note_overrides_note_id", "member_note_overrides", ["note_id"])


def downgrade() -> None:
    op.drop_table("member_note_overrides")
    op.drop_table("member_notes")
