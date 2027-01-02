"""Tenant-scoped persistence. Serialize mutations per workspace, never across tenants."""

import hashlib
import json
import os
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import uuid4

import sqlalchemy as sa
from b2b_core.buyer_schema_v1 import tables
from b2b_core.buyer_search_schema import search_table
from b2b_core.database import get_db
from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

T = tables(sa.MetaData())
T["search"] = search_table(T["account"].metadata)


def now():
    return datetime.now(UTC)


def digest(*args):
    return hashlib.sha256(
        json.dumps(args, sort_keys=True, default=str).encode()
    ).hexdigest()


def require(ok, message, status=409):
    if not ok:
        raise HTTPException(status, message)


class Member(BaseModel):
    workspace: str = Field(pattern=r"^[\w-]{1,64}$")
    user: str = Field(pattern=r"^[\w-]{1,64}$")
    role: Literal["viewer", "editor", "admin"]


class Store:
    def __init__(self, db, member):
        self.db = db
        self.m = member

    def lock(self):
        if self.db.get_bind().dialect.name == "postgresql":
            self.db.execute(
                sa.text("SELECT pg_advisory_xact_lock(hashtextextended(:w, 0))"),
                {"w": "buyers/" + self.m.workspace},
            )

        if hasattr(self, "guard"):
            self.guard()

    def admin(self):
        require(self.m.role == "admin", "仅管理员可操作", 403)

    def scope(self, table):
        return table.c.workspace == self.m.workspace

    def query(self, name, **keys):
        t = T[name]
        stmt = sa.select(t).where(self.scope(t)).filter_by(**keys)
        if name == "account" and self.m.role != "admin":
            stmt = stmt.where(sa.or_(t.c.owner.is_(None), t.c.owner == self.m.user))
        if name == "watch":
            stmt = stmt.where(t.c.member == self.m.user)
        return stmt

    def rows(self, name, **keys):
        return (
            self.db.execute(self.query(name, **keys).order_by(T[name].c.created))
            .mappings()
            .all()
        )

    def find(self, name, **keys):
        return self.db.execute(self.query(name, **keys)).mappings().first()

    def get(self, name, id):
        item = self.find(name, id=id)
        require(item, "记录不存在或不可见", 404)
        return item

    def add(self, name, data, id=None, **cols):
        id = id or uuid4().hex
        self.db.execute(
            T[name]
            .insert()
            .values(workspace=self.m.workspace, id=id, created=now(), data=data, **cols)
        )
        return id

    def update(self, name, id, data, **cols):
        t = T[name]
        self.db.execute(
            t.update().where(self.scope(t), t.c.id == id).values(data=data, **cols)
        )

    def remove(self, name, id):
        t = T[name]
        self.db.execute(t.delete().where(self.scope(t), t.c.id == id))

    def log(self, account, event, **fields):
        self.add(
            "activity", dict(event=event, by=self.m.user, **fields), account=account
        )

    def plan(self):
        tier = json.loads(os.getenv("BUYER_PLANS") or "{}").get(
            self.m.workspace, "pilot"
        )
        cap = {"pilot": 100, "team": 2000}[tier]
        ledger = self.rows("ledger")
        return {
            "tier": tier,
            "cap": cap,
            "used": sum(r["data"].get("units", 0) for r in ledger),
            "cost": sum(r["data"].get("cost", 0) for r in ledger),
        }


def session(request: Request, db: Annotated[Session, Depends(get_db)]):
    raw = request.headers.get("authorization", "")
    members = json.loads(os.getenv("BUYER_MEMBERS") or "{}")
    require(members, "请先配置服务端 BUYER_MEMBERS", 503)
    token = raw.removeprefix("Bearer ")
    require(
        raw.startswith("Bearer ") and len(token) >= 32 and token in members,
        "访问令牌无效",
        401,
    )
    member = Member.model_validate(members[token])
    if request.method != "GET":
        require(member.role != "viewer", "只读成员", 403)
    store = Store(db, member)
    if request.method != "GET":
        store.lock()
    return store
