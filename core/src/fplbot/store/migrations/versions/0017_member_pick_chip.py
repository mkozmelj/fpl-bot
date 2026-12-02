"""The Chip a Member played, kept with their picks (ticket 51, Phase 2).

Additive only (ADR 0003): one nullable column, which the previous image never reads. Advice needs
to know a Free Hit was played from the moment the picks are public; FPL's history, which also
names Chips, is only re-read once the Gameweek is final.

- ``member_picks.chip``: FPL's ``active_chip`` of that Squad, on each of its rows; NULL for none
  (and for picks stored before this).

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("member_picks", sa.Column("chip", sa.String(16), nullable=True))


def downgrade() -> None:
    op.drop_column("member_picks", "chip")
