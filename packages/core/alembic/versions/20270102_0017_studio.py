"""Workspace directory and private jobs. Enable RLS via deployment provisioning only,
so upgrading a standalone installation never makes existing local data invisible."""

import sqlalchemy as sa
from alembic import op
from b2b_core.studio_schema import studio_tables

revision = "20270102_0017"
down_revision = "20270101_0016"
branch_labels = depends_on = None


def upgrade():
    meta = sa.MetaData()
    studio_tables(meta)
    meta.create_all(op.get_bind(), checkfirst=False)


def downgrade():
    meta = sa.MetaData()
    studio_tables(meta)
    meta.drop_all(op.get_bind(), checkfirst=False)
