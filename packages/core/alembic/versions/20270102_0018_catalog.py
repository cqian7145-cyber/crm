"""Private supplier, asset and versioned product catalog."""

import sqlalchemy as sa
from alembic import op
from b2b_core.catalog_schema import catalog_tables
from b2b_core.studio_schema import studio_tables

revision = "20270102_0018"
down_revision = "20270102_0017"
branch_labels = None
depends_on = None


def schema():
    meta = sa.MetaData()
    studio_tables(meta)
    return meta, list(catalog_tables(meta).values())


def upgrade():
    meta, tables = schema()
    meta.create_all(op.get_bind(), tables=tables, checkfirst=False)


def downgrade():
    meta, tables = schema()
    meta.drop_all(op.get_bind(), tables=tables, checkfirst=False)
