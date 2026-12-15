"""add jobs.tailor_report and jobs.cover_letter

Revision ID: d81f3c2b9e54
Revises: b4d2f8e61a07
Create Date: 2026-12-14 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = 'd81f3c2b9e54'
down_revision: Union[str, Sequence[str], None] = 'b4d2f8e61a07'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Tailoring result and cover letter on the job."""
    with op.batch_alter_table('jobs', schema=None) as batch_op:
        batch_op.add_column(sa.Column('tailor_report', sa.JSON(), nullable=True))
        batch_op.add_column(
            sa.Column('cover_letter', sqlmodel.sql.sqltypes.AutoString(), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table('jobs', schema=None) as batch_op:
        batch_op.drop_column('cover_letter')
        batch_op.drop_column('tailor_report')
