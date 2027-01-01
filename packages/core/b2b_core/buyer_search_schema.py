"""Frozen 0016 schema. next_run doubles as the recovery deadline during a lease."""

import sqlalchemy as sa


def search_table(metadata):
    return sa.Table(
        "buyer_search",
        metadata,
        sa.Column("workspace", sa.String(80), primary_key=True),
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False),
        sa.Column("data", sa.JSON, nullable=False),
        sa.Column("lease", sa.String(64)),
        sa.Column("next_run", sa.DateTime(timezone=True), index=True),
    )
