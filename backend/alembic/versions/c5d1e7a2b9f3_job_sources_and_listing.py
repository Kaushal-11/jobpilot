"""jobs: Bundesagentur source and the listing details from alerts and searches

Revision ID: c5d1e7a2b9f3
Revises: a7c3e9f15b42
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c5d1e7a2b9f3"
down_revision: str | None = "a7c3e9f15b42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD = sa.Enum("LINK", "TEXT", "GMAIL", "WATCHLIST", name="jobsource")
_NEW = sa.Enum("LINK", "TEXT", "GMAIL", "WATCHLIST", "ARBEITSAGENTUR", name="jobsource")


def upgrade() -> None:
    with op.batch_alter_table("jobs", schema=None) as batch_op:
        batch_op.alter_column("source", existing_type=_OLD, type_=_NEW, existing_nullable=False)
        batch_op.add_column(sa.Column("listing", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.execute("UPDATE jobs SET source = 'LINK' WHERE source = 'ARBEITSAGENTUR'")
    with op.batch_alter_table("jobs", schema=None) as batch_op:
        batch_op.drop_column("listing")
        batch_op.alter_column("source", existing_type=_NEW, type_=_OLD, existing_nullable=False)
