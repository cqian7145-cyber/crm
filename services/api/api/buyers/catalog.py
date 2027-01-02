"""Tenant-private item catalog with optimistic edits and immutable revisions."""

import base64
import csv
import hashlib
import io
from typing import Literal
from uuid import uuid4

import sqlalchemy as sa
from fastapi import APIRouter
from pydantic import Field, ValidationError

from .industries import PROFILES, rules
from .research import Form, Product, norm
from .store import digest, now, require
from .tenancy import Access, D, audit
from .understanding import Term
from .understanding import router as understanding_router

router = APIRouter(prefix="/api/buyers/catalog")
router.include_router(understanding_router)
S, P, R, L, A = (D[k] for k in ("supplier", "product", "revision", "supply", "asset"))


def row(s, t, id):
    value = (
        s.db.execute(sa.select(t).where(s.scope(t), t.c.id == id)).mappings().first()
    )
    require(value, "资料不存在或不可见", 404)
    return value


def valid(data):
    require("\x00" not in str(data) and "\\x00" not in repr(data), "含有无效字符", 422)


def add(s, t, data, **kw):
    valid(data)
    id = kw.pop("id", uuid4().hex)
    s.db.execute(
        t.insert().values(
            workspace=s.m.workspace,
            id=id,
            actor=s.m.user,
            created=now(),
            data=data,
            **kw,
        )
    )
    return id


def visible_assets(s, ids):
    if not ids:
        return
    require(
        len(ids) == len(set(ids))
        and s.db.scalar(
            sa.select(sa.func.count()).select_from(A).where(s.scope(A), A.c.id.in_(ids))
        )
        == len(ids),
        "附件重复或不可见",
        422,
    )


class Upload(Form):
    name: str = Field(min_length=1, max_length=150)
    base64: str = Field(max_length=1500000)


@router.post("/assets")
def upload(body: Upload, s: Access):
    try:
        raw = base64.b64decode(body.base64, validate=True)
    except ValueError:
        require(False, "无效文件", 422)
    require(0 < len(raw) <= 1048576, "单个附件上限 1 MiB", 413)
    mime = next(
        (
            m
            for h, m in [
                (b"\xff\xd8\xff", "image/jpeg"),
                (b"\x89PNG\r\n\x1a\n", "image/png"),
                (b"%PDF-", "application/pdf"),
            ]
            if raw.startswith(h)
        ),
        None,
    )
    require(mime and "\x00" not in body.name, "仅接受 PNG、JPEG、PDF", 422)
    key = hashlib.sha256(raw).hexdigest()
    existing = s.db.scalar(sa.select(A.c.data).where(s.scope(A), A.c.id == key))
    if existing:
        return dict(id=key, **existing)
    used = s.db.scalar(sa.select(sa.func.sum(A.c.size)).where(s.scope(A))) or 0
    require(used + len(raw) <= 64 * 1024 * 1024, "当前工作区附件已达 64 MiB", 429)
    data = dict(name=body.name, mime=mime, size=len(raw))
    add(s, A, data, id=key, payload=raw, size=len(raw))
    s.db.commit()
    return dict(id=key, **data)


@router.get("/assets/{id}")
def download(id: str, s: Access):
    asset = row(s, A, id)
    return dict(**asset["data"], base64=base64.b64encode(asset["payload"]).decode())


@router.delete("/assets/{id}")
def discard(id: str, s: Access):
    s.admin()
    row(s, A, id)
    for t in (S, R, L):
        require(
            not any(
                id in v.get("assets", [])
                for v in s.db.scalars(sa.select(t.c.data).where(s.scope(t)))
            ),
            "已有档案引用此附件",
        )
    s.db.execute(A.delete().where(s.scope(A), A.c.id == id))
    s.db.commit()
    return dict(ok=True)


class Supplier(Form):
    name: str = Field(min_length=1, max_length=120)
    location: str = Field(min_length=1)
    kind: Literal["工厂", "贸易商", "工坊", "其他"]
    category: str = Field(min_length=1)
    capabilities: str = ""
    capacity: int | None = Field(default=None, gt=0, le=100000000)
    days: int | None = Field(default=None, gt=0, le=3650)
    note: str = ""
    assets: list[str] = Field(default_factory=list, max_length=8)
    verified: bool = False
    proof: str = ""
    version: int = Field(default=0, ge=0)


@router.post("/suppliers")
@router.put("/suppliers/{id}")
def supplier(body: Supplier, s: Access, id: str = ""):
    s.admin()
    require(not body.verified or len(body.proof) >= 3, "审核通过需填写核验依据", 422)
    visible_assets(s, body.assets)
    name_key = digest(norm(body.name))
    duplicate = s.db.scalar(
        sa.select(S.c.id).where(s.scope(S), S.c.name_key == name_key)
    )
    require(not duplicate or duplicate == id, "同名供应商已存在")
    previous = row(s, S, id)["data"] if id else {}
    require(body.version == previous.get("version", 0), "档案已更新，请重新加载")
    data = dict(
        body.model_dump(),
        version=body.version + 1,
        updated=now().isoformat(),
        by=s.m.user,
    )
    valid(data)
    if id:
        s.db.execute(
            S.update()
            .where(s.scope(S), S.c.id == id)
            .values(name_key=name_key, data=data)
        )
    else:
        id = add(s, S, data, name_key=name_key)
    audit(s.db, s.m.workspace, s.m.user, "supplier.save", id)
    s.db.commit()
    return dict(id=id, **data)


class Item(Product):
    name: str = Field(min_length=1, max_length=120)
    sku: str = Field(min_length=1, max_length=80)
    industry: str = ""
    english: str = ""
    keywords: list[Term] = Field(default_factory=list, max_length=10)
    suppliers: list[str] = Field(default_factory=list, max_length=10)
    assets: list[str] = Field(default_factory=list, max_length=8)
    version: int = Field(default=0, ge=0)
    suggestion: str = ""
    confirmed: bool = False
    notes: str = ""


def save(s, body, id=""):
    if body.industry:
        rules(body.industry)
    require(body.markets == ["SG"], "当前搜索市场为新加坡", 422)
    require(
        not body.moq or not body.capacity or body.capacity >= body.moq,
        "产能低于起订量",
        422,
    )
    require(
        len(set(body.suppliers)) == len(body.suppliers), "不能重复关联同一供应商", 422
    )
    visible_assets(s, body.assets)
    if body.suggestion:
        require(body.confirmed, "请确认已核对识别结果", 422)
        draft = row(s, D["suggestion"], body.suggestion)["data"]
        require(
            not draft["image"] or draft["image"] in body.assets,
            "请保留识别所用的图片或解除草稿关联",
            422,
        )
    suppliers = [row(s, S, i) for i in body.suppliers]
    key = digest(norm(body.sku))
    duplicate = s.db.scalar(sa.select(P.c.id).where(s.scope(P), P.c.sku_key == key))
    require(not duplicate or duplicate == id, "SKU 已存在，请编辑原商品")
    old = row(s, P, id) if id else None
    require(
        body.version == (old["version"] if old else 0), "商品版本已变化，请重新加载"
    )
    version = body.version + 1
    data = dict(
        body.model_dump(),
        version=version,
        confirmed_by=s.m.user if body.suggestion else "",
    )
    rid = uuid4().hex
    current = dict(data, revision=rid)
    valid(data)
    if id:
        s.db.execute(
            P.update()
            .where(s.scope(P), P.c.id == id)
            .values(data=current, sku_key=key, version=version)
        )
    else:
        id = add(s, P, current, sku_key=key, version=version)
    add(s, R, data, product=id, version=version, id=rid)
    for vendor in suppliers:
        add(
            s,
            L,
            dict(vendor["data"], id=vendor["id"]),
            revision=rid,
            supplier=vendor["id"],
        )
    audit(s.db, s.m.workspace, s.m.user, "product.version", rid)
    return dict(id=id, **current)


@router.post("/products")
@router.put("/products/{id}")
def product(body: Item, s: Access, id: str = ""):
    value = save(s, body, id)
    s.db.commit()
    return value


@router.get("/products/{id}/history")
def history(id: str, s: Access):
    row(s, P, id)
    result = []
    revs = sa.select(R).where(s.scope(R), R.c.product == id)
    supplies = {}
    for link in s.db.execute(
        sa.select(L.c.revision, L.c.data).where(
            s.scope(L), L.c.revision.in_(revs.with_only_columns(R.c.id))
        )
    ):
        supplies.setdefault(link.revision, []).append(link.data)
    rows = s.db.execute(revs.order_by(R.c.version.desc())).all()
    ids = {r.data["suggestion"] for r in rows if r.data["suggestion"]}
    suggestions = {}
    if ids:
        t = D["suggestion"]
        suggestions = {
            v.id: dict(v.data, at=v.created)
            for v in s.db.execute(sa.select(t).where(s.scope(t), t.c.id.in_(ids)))
        }
    for r in rows:
        result.append(
            dict(
                **r.data,
                revision=r.id,
                by=r.actor,
                at=r.created,
                snapshots=supplies.get(r.id, []),
                original=suggestions.get(r.data["suggestion"]),
            )
        )
    return result


@router.get("")
def catalog(s: Access):
    def read(t):
        return [
            dict(id=r.id, **r.data)
            for r in s.db.execute(
                sa.select(t.c.id, t.c.data)
                .where(s.scope(t))
                .order_by(t.c.created.desc())
            )
        ]

    return dict(products=read(P), suppliers=read(S), assets=read(A), templates=PROFILES)


class Import(Form):
    content: str = Field(max_length=400000)
    preview: str = ""


@router.post("/import")
def bulk(body: Import, s: Access):
    items = []
    vendors = {
        norm(r.data["name"]): r.id
        for r in s.db.execute(sa.select(S.c.id, S.c.data).where(s.scope(S)))
    }
    reader = csv.DictReader(io.StringIO(body.content.lstrip("\ufeff")), strict=True)
    fields = {
        "sku",
        "name",
        "category",
        "industry",
        "supplier",
        "english",
        "spec",
        "moq",
        "capacity",
        "cents",
        "currency",
        "notes",
    }
    try:
        headers = reader.fieldnames or []
        require(
            len(set(headers)) == len(headers)
            and {"sku", "name", "category"} <= set(headers) <= fields,
            "请按模板检查 CSV 列名",
            422,
        )
        seen = set(s.db.scalars(sa.select(P.c.sku_key).where(s.scope(P))))
        for line, r in enumerate(reader, 2):
            require(
                line <= 101 and None not in r and None not in r.values(),
                f"第 {line} 行列数异常或超过 100 行",
                422,
            )
            values = {k: v.strip() for k, v in r.items() if v.strip()}
            vendor = norm(values.pop("supplier", ""))
            require(not vendor or vendor in vendors, f"第 {line} 行供应商不存在", 422)
            values.setdefault("currency", "CNY")
            item = Item(
                **values, markets=["SG"], suppliers=[vendors[vendor]] if vendor else []
            )
            valid(item.model_dump())
            key = digest(norm(item.sku))
            require(key not in seen, f"第 {line} 行 SKU 重复", 409)
            if item.industry:
                rules(item.industry)
            require(
                not item.moq or not item.capacity or item.capacity >= item.moq,
                f"第 {line} 行产能不足",
                422,
            )
            seen.add(key)
            items.append(item)
    except (csv.Error, ValidationError):
        require(False, f"第 {reader.line_num} 行格式错误", 422)
    require(items, "未找到商品", 422)
    key = digest(s.m.workspace, s.m.user, [x.model_dump() for x in items])
    if not body.preview:
        return dict(preview=key, total=len(items), rows=items[:5])
    require(key == body.preview, "数据已变化，请重新预览")
    for item in items:
        save(s, item)
    s.db.commit()
    return dict(total=len(items))
