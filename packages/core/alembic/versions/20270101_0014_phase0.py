"""Durable tasks, operation receipts, distinct simulations and encrypted mail credentials."""

import sqlalchemy as sa
from alembic import op
from b2b_core.crypto import MailSecret
from b2b_core.phase0_schema import tables

revision = "20270101_0014"
down_revision = "20270101_0013"
branch_labels = depends_on = None

STATUS = {
    ("email_logs", "status"): "QUEUED SENDING SENT FAILED CANCELLED REPLIED",
    ("wa_messages", "status"): "PENDING SENT FAILED CANCELLED RECEIVED",
    ("email_replies", "draft_status"): "NOT_NEEDED PENDING APPROVED_SENT DISCARDED",
    ("wa_messages", "draft_status"): "NOT_NEEDED PENDING APPROVED_SENT DISCARDED",
}


def change(up):
    for (table, field), old in STATUS.items():
        name = f"ck_{table}_{field}"
        op.drop_constraint(name, table, type_="check")
        if not up:
            fallback = "DISCARDED" if field == "draft_status" else "CANCELLED"
            op.execute(
                f"UPDATE {table} SET {field}='{fallback}' WHERE {field} IN ('SIMULATED','UNKNOWN')"
            )
        options = old.split() + (["SIMULATED", "UNKNOWN"] if up else [])
        op.create_check_constraint(name, table, f"{field} IN {tuple(options)}")


def passwords(up):
    conn = op.get_bind()
    if up:
        for key in ("smtp_password", "imap_password"):
            op.alter_column("sending_accounts", key, type_=sa.Text())
    secret = MailSecret()
    for row in conn.execute(
        sa.text("SELECT id,smtp_password,imap_password FROM sending_accounts")
    ).mappings():
        values = {
            k: secret.process_bind_param(row[k], None)
            if up
            else secret.process_result_value(row[k], None)
            for k in ("smtp_password", "imap_password")
        }
        conn.execute(
            sa.text(
                "UPDATE sending_accounts SET smtp_password=:smtp_password,imap_password=:imap_password WHERE id=:id"
            ),
            dict(values, id=row["id"]),
        )
    if not up:
        for key in ("smtp_password", "imap_password"):
            op.alter_column("sending_accounts", key, type_=sa.String(512))


def upgrade():
    job, receipt = tables(sa.MetaData())
    job.create(op.get_bind())
    receipt.create(op.get_bind())
    op.create_foreign_key(
        "fk_acquisition_job_task",
        job.name,
        "acquisition_tasks",
        ["task_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.add_column("email_logs", sa.Column("simulated_at", sa.DateTime(timezone=True)))
    op.add_column("acquisition_tasks", sa.Column("source_policy", sa.JSON))
    op.add_column(
        "leads",
        sa.Column(
            "research_origin",
            sa.String(24),
            nullable=False,
            server_default="UNVERIFIED",
        ),
    )
    op.add_column(
        "intent_signals",
        sa.Column(
            "research_origin",
            sa.String(24),
            nullable=False,
            server_default="UNVERIFIED",
        ),
    )
    op.execute(
        "UPDATE system_settings SET runtime_mode='LIVE_DISCOVERY' WHERE runtime_mode='LIVE'"
    )
    change(True)
    passwords(True)


def downgrade():
    passwords(False)
    change(False)
    op.drop_column("intent_signals", "research_origin")
    op.drop_column("leads", "research_origin")
    op.drop_column("acquisition_tasks", "source_policy")
    op.drop_column("email_logs", "simulated_at")
    op.drop_table("operation_receipts")
    op.drop_table("acquisition_jobs")
