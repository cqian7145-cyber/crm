"""Opt-in buyer workspace. No backfill of unverified leads."""

import sqlalchemy as sa
from alembic import op
from b2b_core.buyer_schema_v1 import tables

revision = "20270101_0013"
down_revision = "20261230_0012"
branch_labels = depends_on = None


def schema():
    metadata = sa.MetaData()
    tables(metadata)
    return metadata


def upgrade():
    schema().create_all(op.get_bind(), checkfirst=False)


def downgrade():
    schema().drop_all(op.get_bind(), checkfirst=False)
