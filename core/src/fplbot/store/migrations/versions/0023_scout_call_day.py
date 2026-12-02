"""The day the "scout" job called Claude, for ``/status`` (Phase 2).

Additive only (ADR 0003): one nullable column, which the previous image never reads.

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("scout_runs", sa.Column("called_on", sa.Date(), nullable=True))


def downgrade() -> None:
    op.drop_column("scout_runs", "called_on")
