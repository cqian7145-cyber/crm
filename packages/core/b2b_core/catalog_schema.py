"""Frozen 0018. Separate immutable item revisions from editable directory entries."""

import sqlalchemy as sa


def catalog_tables(meta):
    def col(name, kind=sa.String(64), **kw):
        return sa.Column(name, kind, nullable=False, **kw)

    def fk(field, table):
        return sa.ForeignKeyConstraint(
            ["workspace", field],
            ["studio_" + table + ".workspace", "studio_" + table + ".id"],
        )

    def table(name, *args):
        return sa.Table(
            "studio_" + name,
            meta,
            col("workspace", sa.String(80), primary_key=True),
            col("id", primary_key=True),
            col("created", sa.DateTime(timezone=True)),
            col("actor"),
            col("data", sa.JSON),
            sa.ForeignKeyConstraint(["workspace"], ["studio_workspace.workspace"]),
            *args,
        )

    return {
        "supplier": table(
            "supplier", col("name_key"), sa.UniqueConstraint("workspace", "name_key")
        ),
        "product": table(
            "product",
            col("sku_key"),
            col("version", sa.Integer),
            sa.UniqueConstraint("workspace", "sku_key"),
        ),
        "revision": table(
            "revision",
            col("product"),
            fk("product", "product"),
            col("version", sa.Integer),
            sa.UniqueConstraint("workspace", "product", "version"),
        ),
        "supply": table(
            "supply",
            col("revision"),
            fk("revision", "revision"),
            col("supplier"),
            fk("supplier", "supplier"),
            sa.UniqueConstraint("workspace", "revision", "supplier"),
        ),
        "asset": table(
            "asset", col("payload", sa.LargeBinary), col("size", sa.Integer)
        ),
        "suggestion": table("suggestion"),
    }
