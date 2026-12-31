"""Frozen 0013 table definitions. Add subsequent changes in new migrations."""

import sqlalchemy as sa


def tables(metadata):
    def table(name, *columns, unique=()):
        return sa.Table(
            "buyer_" + name,
            metadata,
            sa.Column("workspace", sa.String(80), primary_key=True),
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("created", sa.DateTime(timezone=True), nullable=False),
            sa.Column("data", sa.JSON, nullable=False),
            *columns,
            *([sa.UniqueConstraint("workspace", *unique)] if unique else []),
        )

    def link(parent):
        return sa.ForeignKeyConstraint(
            ["workspace", parent],
            [f"buyer_{parent}.workspace", f"buyer_{parent}.id"],
            ondelete="CASCADE",
        )

    def key(name):
        return sa.Column(name, sa.String(64), nullable=False)

    def child(name, *columns, **kw):
        return table(
            name,
            key("account"),
            link("account"),
            sa.Index(f"ix_buyer_{name}_account", "workspace", "account"),
            *columns,
            **kw,
        )

    return {
        "account": table(
            "account",
            key("identity"),
            sa.Column("owner", sa.String(80)),
            unique=("identity",),
        ),
        "source": table("source"),
        "task": table("task", key("source"), link("source")),
        "evidence": child("evidence", key("source"), link("source")),
        "location": child("location"),
        "contact": child("contact"),
        "match": child("match", key("task"), link("task"), unique=("task", "account")),
        "opportunity": child("opportunity", unique=("account",)),
        "activity": child("activity"),
        "quote": child(
            "quote",
            sa.Column("version", sa.Integer, nullable=False),
            unique=("account", "version"),
        ),
        "watch": table("watch", key("member")),
        "alert": child("alert", key("watch"), link("watch")),
        "ledger": table("ledger"),
        "suppression": table("suppression"),
    }
