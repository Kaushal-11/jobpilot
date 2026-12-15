"""watchlist agent: optional careers link, locations and last-check results

Revision ID: f3b8a1c6d290
Revises: e5a7c9d1b382
Create Date: 2026-12-14 23:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel

import app.models._common


# revision identifiers, used by Alembic.
revision: str = 'f3b8a1c6d290'
down_revision: Union[str, Sequence[str], None] = 'e5a7c9d1b382'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_OLD_ATS = sa.Enum('GREENHOUSE', 'LEVER', 'PERSONIO', 'SMARTRECRUITERS', 'HTML', name='atskind')
_NEW_ATS = sa.Enum(
    'GREENHOUSE', 'LEVER', 'PERSONIO', 'SMARTRECRUITERS', 'ASHBY', 'WORKDAY', 'HTML',
    name='atskind',
)


def upgrade() -> None:
    """Companies can wait for discovery; each keeps the result of its last check."""
    with op.batch_alter_table('watchlist', schema=None) as batch_op:
        batch_op.alter_column(
            'careers_url', existing_type=sqlmodel.sql.sqltypes.AutoString(length=2000),
            nullable=True,
        )
        batch_op.alter_column('ats', existing_type=_OLD_ATS, type_=_NEW_ATS, existing_nullable=False)
        batch_op.add_column(sa.Column('locations', sqlmodel.sql.sqltypes.AutoString(length=300), nullable=True))
        batch_op.add_column(sa.Column('careers_source_url', sqlmodel.sql.sqltypes.AutoString(length=2000), nullable=True))
        batch_op.add_column(sa.Column('last_status', sa.Enum('OK', 'ERROR', 'NEEDS_URL', name='checkstatus'), nullable=True))
        batch_op.add_column(sa.Column('last_error', sqlmodel.sql.sqltypes.AutoString(length=1000), nullable=True))
        batch_op.add_column(sa.Column('last_found', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('last_new_job_ids', sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('watchlist', schema=None) as batch_op:
        batch_op.drop_column('last_new_job_ids')
        batch_op.drop_column('last_found')
        batch_op.drop_column('last_error')
        batch_op.drop_column('last_status')
        batch_op.drop_column('careers_source_url')
        batch_op.drop_column('locations')
        batch_op.alter_column('ats', existing_type=_NEW_ATS, type_=_OLD_ATS, existing_nullable=False)
        batch_op.alter_column(
            'careers_url', existing_type=sqlmodel.sql.sqltypes.AutoString(length=2000),
            nullable=False,
        )
