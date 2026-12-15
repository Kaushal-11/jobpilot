"""watchlist: manual-check status

Revision ID: a7c3e9f15b42
Revises: f3b8a1c6d290
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a7c3e9f15b42"
down_revision: str | None = "f3b8a1c6d290"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD = sa.Enum("OK", "ERROR", "NEEDS_URL", name="checkstatus")
_NEW = sa.Enum("OK", "ERROR", "NEEDS_URL", "MANUAL", name="checkstatus")


def upgrade() -> None:
    with op.batch_alter_table("watchlist", schema=None) as batch_op:
        batch_op.alter_column("last_status", existing_type=_OLD, type_=_NEW, existing_nullable=True)


def downgrade() -> None:
    op.execute("UPDATE watchlist SET last_status = 'ERROR' WHERE last_status = 'MANUAL'")
    with op.batch_alter_table("watchlist", schema=None) as batch_op:
        batch_op.alter_column("last_status", existing_type=_NEW, type_=_OLD, existing_nullable=True)
