"""Capture evidence and bind idempotent task requests to their exact input."""

import sqlalchemy as sa
from alembic import op

revision = "20270101_0015"
down_revision = "20270101_0014"
branch_labels = depends_on = None


def upgrade():
    op.add_column("leads", sa.Column("research_evidence", sa.JSON))
    op.add_column("acquisition_tasks", sa.Column("request_key", sa.String(96)))
    op.add_column("acquisition_tasks", sa.Column("request_hash", sa.String(96)))
    op.create_unique_constraint(
        "uq_acquisition_request", "acquisition_tasks", ["request_key"]
    )


def downgrade():
    op.drop_constraint("uq_acquisition_request", "acquisition_tasks", type_="unique")
    op.drop_column("acquisition_tasks", "request_hash")
    op.drop_column("acquisition_tasks", "request_key")
    op.drop_column("leads", "research_evidence")
