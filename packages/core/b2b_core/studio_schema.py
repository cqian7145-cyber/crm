"""Immutable schema for migration 0017. Identity and queue directories contain no buyer payloads."""

import sqlalchemy as sa


def studio_tables(meta):
    def key(name):
        return sa.Column(name, sa.String(80), primary_key=True)

    def field(name, length=100):
        return sa.Column(name, sa.String(length), nullable=False)

    def stamp(name):
        return sa.Column(name, sa.DateTime(timezone=True), nullable=False)

    def scoped(name, *cols):
        return sa.Table("studio_" + name, meta, key("workspace"), *cols)

    return {
        "workspace": scoped(
            "workspace",
            field("name"),
            field("owner", 64),
            stamp("created"),
            sa.UniqueConstraint("owner"),
        ),
        "membership": scoped(
            "membership",
            key("uid"),
            field("email", 320),
            field("role", 12),
            sa.ForeignKeyConstraint(
                ["workspace"], ["studio_workspace.workspace"], ondelete="CASCADE"
            ),
            sa.CheckConstraint("role in ('owner','admin','editor','viewer')"),
            sa.Index("ix_member_uid", "uid"),
        ),
        "invite": scoped(
            "invite",
            key("id"),
            field("email", 320),
            field("role"),
            stamp("expires"),
            field("issuer"),
        ),
        "audit": scoped(
            "audit",
            key("id"),
            stamp("created"),
            field("actor"),
            field("action"),
            field("target"),
        ),
        "job": scoped(
            "job",
            key("id"),
            field("actor"),
            field("state"),
            stamp("created"),
            stamp("due"),
            field("lease"),
            sa.Column("data", sa.JSON, nullable=False),
            sa.Index("ix_studio_due", "state", "due"),
        ),
        "limit": scoped(
            "limit", key("id"), sa.Column("used", sa.Integer, nullable=False)
        ),
        "feedback": scoped(
            "feedback",
            key("id"),
            field("actor"),
            stamp("created"),
            sa.Column("data", sa.JSON, nullable=False),
        ),
    }
