"""Persistent buyer discovery schedules."""
import sqlalchemy as sa
from alembic import op
from b2b_core.buyer_search_schema import search_table

revision = "20270101_0016"
down_revision = "20270101_0015"
branch_labels = depends_on = None


def upgrade():
    search_table(sa.MetaData()).create(op.get_bind())


def downgrade():
    op.drop_table("buyer_search")
