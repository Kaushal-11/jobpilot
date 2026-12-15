"""add jobs.gap_report, answers.why and answers.skill

Revision ID: b4d2f8e61a07
Revises: 7c1e5a9d3f20
Create Date: 2026-12-14 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = 'b4d2f8e61a07'
down_revision: Union[str, Sequence[str], None] = '7c1e5a9d3f20'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Gap analysis output on the job; context for each question card."""
    with op.batch_alter_table('jobs', schema=None) as batch_op:
        batch_op.add_column(sa.Column('gap_report', sa.JSON(), nullable=True))
    with op.batch_alter_table('answers', schema=None) as batch_op:
        batch_op.add_column(sa.Column('why', sqlmodel.sql.sqltypes.AutoString(), nullable=True))
        batch_op.add_column(
            sa.Column('skill', sqlmodel.sql.sqltypes.AutoString(length=200), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table('answers', schema=None) as batch_op:
        batch_op.drop_column('skill')
        batch_op.drop_column('why')
    with op.batch_alter_table('jobs', schema=None) as batch_op:
        batch_op.drop_column('gap_report')
