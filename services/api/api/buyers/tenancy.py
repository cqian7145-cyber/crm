"""Identity is established by Supabase. Workspace selection is always checked in SQL."""

import os
import secrets
from datetime import timedelta
from typing import Annotated, Literal
from uuid import UUID, uuid4

import httpx
import sqlalchemy as sa
from b2b_core.catalog_schema import catalog_tables
from b2b_core.database import get_db
from b2b_core.studio_schema import studio_tables
from fastapi import APIRouter, Depends, Request
from pydantic import Field
from sqlalchemy.orm import Session

from .research import Form
from .store import Member, Store, digest, now, require

D = studio_tables(sa.MetaData())
D.update(catalog_tables(D["workspace"].metadata))
W, M, I, A = (D[k] for k in ("workspace", "membership", "invite", "audit"))
router = APIRouter(prefix="/api/studio")
Database = Annotated[Session, Depends(get_db)]


@sa.event.listens_for(Session, "after_begin")
def scope_transaction(db, transaction, conn):
    if "studio" in db.info and conn.dialect.name == "postgresql":
        uid, workspace = db.info["studio"]
        conn.execute(
            sa.text(
                "select set_config('studio.uid',:u,true),set_config('studio.workspace',:w,true)"
            ),
            dict(u=uid, w=workspace),
        )


def bind(db, uid, workspace=""):
    if db.in_transaction():
        db.rollback()
    db.info["studio"] = (uid, workspace)


def identity(request: Request):
    bearer = request.headers.get("authorization", "")
    require(bearer.startswith("Bearer ") and 16 < len(bearer) < 8192, "请登录", 401)
    try:
        resp = httpx.get(
            os.environ["SUPABASE_URL"].rstrip("/") + "/auth/v1/user",
            headers={
                "Authorization": bearer,
                "apikey": os.environ["SUPABASE_PUBLISHABLE_KEY"],
            },
            timeout=6,
            trust_env=False,
        )
        require(resp.status_code not in (401, 403), "登录已失效", 401)
        resp.raise_for_status()
        user = resp.json()
        require(
            user.get("email_confirmed_at")
            and user.get("email")
            and not user.get("is_anonymous"),
            "请先验证邮箱",
            403,
        )
        return str(UUID(user["id"])), user["email"].lower()
    except (KeyError, ValueError, AttributeError, TypeError, httpx.HTTPError):
        require(False, "认证服务暂不可用", 503)


Identity = Annotated[tuple[str, str], Depends(identity)]


def audit(db, w, uid, action, target=""):
    db.execute(
        A.insert().values(
            workspace=w,
            id=uuid4().hex,
            created=now(),
            actor=uid,
            action=action,
            target=target[:100],
        )
    )


def membership(db, w, uid):
    return db.scalar(sa.select(M.c.role).where(M.c.workspace == w, M.c.uid == uid))


def cloud_session(request: Request, db: Database, user: Identity):
    uid, email = user
    w = request.headers.get("x-workspace", "")
    require(len(w) == 32 and w.isalnum(), "请选择工作区", 403)
    bind(db, uid, w)
    write = request.method != "GET"
    role = membership(db, w, uid)
    require(role and (not write or role != "viewer"), "没有工作区权限", 403)
    allowed = "admin" if role == "owner" else role
    s = Store(db, Member(workspace=w, user=uid, role=allowed))
    s.team_role = role

    def verify():
        require(membership(db, w, uid) == role, "请刷新成员权限", 403)

    s.guard = verify
    if write:
        s.lock()
        audit(
            db,
            w,
            uid,
            request.method + " " + request.scope["route"].path,
            request.path_params.get("aid", ""),
        )
    return s


Access = Annotated[Store, Depends(cloud_session)]


@router.get("/me")
def me(db: Database, user: Identity):
    uid, email = user
    bind(db, uid)
    rows = (
        db.execute(
            sa.select(W.c.workspace, W.c.name, M.c.role)
            .join(M)
            .where(M.c.uid == uid)
            .order_by(W.c.created)
        )
        .mappings()
        .all()
    )
    return dict(uid=uid, email=email, workspaces=rows)


class Create(Form):
    name: str = Field(min_length=1, max_length=80)


@router.post("/workspaces")
def create(body: Create, db: Database, user: Identity):
    uid, email = user
    w = uuid4().hex
    bind(db, uid, w)
    try:
        db.execute(
            W.insert().values(workspace=w, name=body.name, owner=uid, created=now())
        )
        db.execute(M.insert().values(workspace=w, uid=uid, email=email, role="owner"))
        audit(db, w, uid, "create")
        db.commit()
    except sa.exc.IntegrityError:
        db.rollback()
        require(False, "试用账号只能创建一个工作区")
    return dict(workspace=w)


class Invitation(Form):
    email: str = Field(max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    role: Literal["admin", "editor", "viewer"]


@router.post("/invitations")
def invite(body: Invitation, s: Access):
    s.admin()
    require(
        s.team_role == "owner" or body.role != "admin", "仅所有者可以邀请管理员", 403
    )
    w = s.m.workspace
    code = w + "." + secrets.token_urlsafe(32)
    email = body.email.lower()
    s.db.execute(I.delete().where(I.c.workspace == w, I.c.email == email))
    s.db.execute(
        I.insert().values(
            workspace=w,
            id=digest(code),
            issuer=s.m.user,
            email=email,
            role=body.role,
            expires=now() + timedelta(days=7),
        )
    )
    s.db.commit()
    return dict(code=code)


class Join(Form):
    code: str = Field(pattern=r"^[0-9a-f]{32}\.[a-zA-Z0-9_-]{43}$")


@router.post("/join")
def join(body: Join, db: Database, user: Identity):
    uid, email = user
    w = body.code[:32]
    bind(db, uid, w)
    Store(db, Member(workspace=w, user=uid, role="viewer")).lock()
    row = (
        db.execute(
            I.delete()
            .where(
                I.c.workspace == w,
                I.c.id == digest(body.code),
                I.c.email == email,
                I.c.expires > now(),
            )
            .returning(I)
        )
        .mappings()
        .first()
    )
    require(
        row and membership(db, w, row["issuer"]) in ("admin", "owner"),
        "邀请码已失效或邮箱不匹配",
        403,
    )
    require(not membership(db, w, uid), "已加入该工作区")
    db.execute(M.insert().values(workspace=w, uid=uid, email=email, role=row["role"]))
    audit(db, w, uid, "join")
    db.commit()
    return dict(workspace=w)


@router.get("/members")
def members(s: Access):
    s.admin()
    return dict(
        members=s.db.execute(sa.select(M).where(s.scope(M))).mappings().all(),
        audit=s.db.execute(
            sa.select(A).where(s.scope(A)).order_by(A.c.created.desc()).limit(30)
        )
        .mappings()
        .all(),
    )


@router.delete("/members/{uid}")
def remove(uid: str, s: Access):
    s.admin()
    w = s.m.workspace
    role = membership(s.db, w, uid)
    require(
        role and role != "owner" and (role != "admin" or s.team_role == "owner"),
        "不能移除此成员",
        403,
    )
    s.db.execute(M.delete().where(s.scope(M), M.c.uid == uid))
    s.db.execute(I.delete().where(s.scope(I), I.c.issuer == uid))
    audit(s.db, w, s.m.user, "remove", uid)
    s.db.commit()
    return {"ok": True}


def reserve_research(s, aid):
    """Charge the request, not just successful completions. Commit before external I/O."""
    limit = D["limit"]
    key = "research-" + now().date().isoformat()
    used = s.db.scalar(sa.select(limit.c.used).where(s.scope(limit), limit.c.id == key))
    require((used or 0) < 30, "已达到每日 30 次外部研究上限", 429)
    if used is None:
        s.db.execute(limit.insert().values(workspace=s.m.workspace, id=key, used=1))
    else:
        s.db.execute(
            limit.update()
            .where(s.scope(limit), limit.c.id == key)
            .values(used=used + 1)
        )
    audit(s.db, s.m.workspace, s.m.user, "research.requested", aid)
    s.db.commit()
