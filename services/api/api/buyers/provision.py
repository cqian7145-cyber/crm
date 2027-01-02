"""One-shot privileged operation for a dedicated Studio PostgreSQL database."""

import os
import re

import sqlalchemy as sa
from b2b_core.database import engine

from .store import T
from .tenancy import D

TABLES = [t.name for t in [*D.values(), *T.values()]]
ROLE = "studio_runtime"


def provision(db, password):
    if not re.fullmatch("[a-fA-F0-9]{48,96}", password):
        raise ValueError("Generate STUDIO_DB_PASSWORD with openssl rand -hex 32")
    sql = db.exec_driver_sql
    sql("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
    if not sql("SELECT 1 FROM pg_roles WHERE rolname='studio_runtime'").scalar():
        sql("CREATE ROLE studio_runtime LOGIN")
    if sql(
        "SELECT 1 FROM pg_auth_members WHERE member='studio_runtime'::regrole"
    ).scalar():
        raise RuntimeError("Studio role must not inherit other privileges")
    sql(
        f"ALTER ROLE studio_runtime LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD '{password}'"
    )
    sql("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM studio_runtime")
    for table in TABLES:
        sql(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        sql(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        for policy in ("tenant", "directory"):
            sql(f"DROP POLICY IF EXISTS {policy} ON {table}")
        condition = "workspace=current_setting('studio.workspace',true)"
        sql(
            f"CREATE POLICY tenant ON {table} TO {ROLE} USING ({condition}) WITH CHECK ({condition})"
        )
        rights = (
            "SELECT, INSERT"
            if table
            in (
                "studio_audit",
                "studio_workspace",
                "studio_revision",
                "studio_supply",
                "studio_suggestion",
            )
            else "SELECT, INSERT, UPDATE, DELETE"
        )
        sql(f"GRANT {rights} ON {table} TO {ROLE}")
    sql("""CREATE POLICY directory ON studio_membership FOR SELECT TO studio_runtime
        USING (uid=current_setting('studio.uid',true))""")
    sql("""CREATE POLICY directory ON studio_workspace FOR SELECT TO studio_runtime USING
        (workspace IN (SELECT workspace FROM studio_membership WHERE uid=current_setting('studio.uid',true)))""")
    # No job payloads, user IDs or email addresses are exposed to the scheduler.
    sql("""CREATE OR REPLACE FUNCTION public.studio_due() RETURNS SETOF text
        LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog AS $$
        SELECT workspace::text FROM public.studio_job WHERE state IN ('queued','running')
        AND due <= now() GROUP BY workspace ORDER BY min(due) LIMIT 100 $$""")
    sql("REVOKE ALL ON FUNCTION public.studio_due() FROM PUBLIC")
    sql("GRANT EXECUTE ON FUNCTION public.studio_due() TO studio_runtime")


def check(conn):
    if conn.scalar(
        sa.text("""SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        JOIN pg_roles r ON r.rolname=current_user WHERE n.nspname='public' AND c.relname=ANY(:names)
        AND current_user='studio_runtime' AND NOT r.rolsuper AND NOT r.rolbypassrls AND c.relowner<>r.oid
        AND c.relrowsecurity AND c.relforcerowsecurity"""),
        dict(names=TABLES),
    ) != len(TABLES):
        raise RuntimeError(
            "Studio requires provisioned schema and a restricted RLS role"
        )


if __name__ == "__main__":
    with engine.begin() as conn:
        provision(conn, os.environ["STUDIO_DB_PASSWORD"])
