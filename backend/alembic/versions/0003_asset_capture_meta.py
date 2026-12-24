"""evidence asset capture metadata (EXIF/XMP read from uploaded photos)

Revision ID: 0003
Revises: 0002
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0003'
down_revision: Union[str, Sequence[str], None] = '0002'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('evidence_assets', sa.Column('capture_meta', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('evidence_assets', 'capture_meta')
