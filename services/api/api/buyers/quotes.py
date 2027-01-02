"""Versioned quote → approved PI → explicit submission → provider reconciliation."""

import html
import os
from datetime import date
from typing import Annotated, Literal

import httpx
from b2b_core import policy
from fastapi import Depends
from pydantic import Field

from api.esign.provider import DocuSealProvider

from .research import Form
from .router import blocked, match_info, router
from .store import Store, digest, now, require, session


class Quote(Form):
    task: str
    quantity: int = Field(gt=0, le=10000000)
    shipping: int = Field(ge=0, le=100000000)
    term: Literal["FOB", "EXW", "CIF", "DAP", "FCA"]
    port: str = Field(min_length=2)
    seller: str = Field(min_length=2)
    valid_until: date
    terms: str = Field(min_length=2)


def permitted(s, a, task):
    t, m, e = match_info(s, a["id"], task)
    op = s.find("opportunity", account=a["id"])
    require(
        not blocked(s, a)
        and m["data"].get("label") == "fit"
        and op
        and op["data"].get("consent")
        and op["data"]["consent"] == e["data"]["email"],
        "需核实匹配及许可，已拒绝的客户不能报价",
        403,
    )
    return t, e["data"]


@router.post("/accounts/{aid}/quotes")
def quote(aid: str, b: Quote, s: Annotated[Store, Depends(session)]):
    a = s.get("account", aid)
    t, e = permitted(s, a, b.task)
    p = t["product"]
    require(
        p["moq"] and p["capacity"] and p["cents"] and p["spec"],
        "本次研究未填写完整供货条件，不能报价",
    )
    require(p["moq"] <= b.quantity <= p["capacity"], "超出起订量或供应能力")
    require(b.valid_until >= now().date(), "报价已过期")
    previous = s.rows("quote", account=aid)
    require(
        not any(
            r["data"]["state"] in ("pending", "submitting", "unknown", "signed")
            for r in previous
        ),
        "客户存在待签、待核对或已签版本",
    )
    version = len(previous) + 1
    snapshot = dict(
        **b.model_dump(mode="json"),
        product=p,
        product_version=t["version"],
        buyer=e["name"],
        email=e["email"],
        total=p["cents"] * b.quantity + b.shipping,
    )
    number = "PI-" + digest(s.m.workspace, aid, version, snapshot)[:16].upper()
    qid = s.add(
        "quote",
        {"snapshot": snapshot, "number": number, "state": "draft"},
        account=aid,
        version=version,
    )
    s.log(aid, "quote", number=number, version=version)
    s.db.commit()
    return {"id": qid, "number": number, "version": version}


def render_pi(q):
    b = q["snapshot"]
    p = b["product"]
    fields = {
        "Seller": b["seller"],
        "Buyer": b["buyer"],
        "SKU": p["sku"],
        "Specification": p["spec"],
        "Quantity": b["quantity"],
        "Unit price": f"{p['cents'] / 100:.2f}",
        "Shipping": f"{b['shipping'] / 100:.2f}",
        "Total": f"{p['currency']} {b['total'] / 100:.2f}",
        "Delivery": b["term"] + " " + b["port"],
        "Terms": b["terms"],
        "Valid until": b["valid_until"],
    }
    return (
        "<h1>Proforma Invoice "
        + q["number"]
        + "</h1>"
        + "".join(f"<p>{k}: {html.escape(str(v))}</p>" for k, v in fields.items())
    )


@router.get("/accounts/{aid}/quotes/{qid}")
def pi(aid: str, qid: str, s: Annotated[Store, Depends(session)]):
    s.get("account", aid)
    q = s.get("quote", qid)
    require(
        q["account"] == aid and q["data"]["state"] in ("approved", "pending", "signed"),
        "PI 尚未批准",
    )
    require(q["version"] == len(s.rows("quote", account=aid)), "已有新版")
    return {"html": render_pi(q["data"])}


def provider():
    url = os.getenv("BUYER_DOCUSEAL_URL", "")
    key = os.getenv("BUYER_DOCUSEAL_KEY", "")
    require(url.startswith("https://") and key, "未启用签署服务", 503)
    return DocuSealProvider(url, key, timeout_sec=10)


class Decision(Form):
    action: Literal["approve", "submit", "sync"]
    number: str
    submission_id: str = Field(default="", pattern=r"^\d{0,20}$")


@router.post("/accounts/{aid}/quotes/{qid}")
def decide(aid: str, qid: str, b: Decision, s: Annotated[Store, Depends(session)]):
    s.admin()
    a = s.get("account", aid)
    record = s.get("quote", qid)
    q = dict(record["data"])
    require(
        record["account"] == aid
        and q["number"] == b.number
        and record["version"] == len(s.rows("quote", account=aid)),
        "请核对最新报价",
    )
    snapshot = q["snapshot"]
    if b.action != "sync":
        permitted(s, a, snapshot["task"])
        require(snapshot["valid_until"] >= now().date().isoformat(), "已过有效期")
    if b.action == "approve":
        require(q["state"] == "draft", "已审批")
        q.update(state="approved", approved_by=s.m.user)
    elif b.action == "submit":
        require(q["state"] == "approved", "请先审批或查询已提交记录")
        client = provider()

        def check_signing():
            try:
                policy.external(s.db, "buyer-sign")
            except policy.PolicyDenied:
                require(False, "需启用正式模式且未暂停", 403)

        check_signing()
        q.update(state="submitting")
        s.update("quote", qid, q)
        s.log(aid, "submitting", number=b.number)
        # Never retry an ambiguous network write. The durable marker survives crashes.
        s.db.commit()
        try:
            check_signing()
            result = client.create_submission_from_html(
                document_number=b.number,
                title="Proforma Invoice",
                html_content=render_pi(q)
                + '<signature-field role="Buyer" name="Signature"></signature-field>',
                buyer_name=snapshot["buyer"],
                buyer_email=snapshot["email"],
                metadata={"pi": b.number},
            )
            ident = result.external_submission_id
            q.update(
                state="pending" if ident.isdigit() else "unknown",
                external=ident if ident.isdigit() else "",
            )
        except (httpx.HTTPError, ValueError, AttributeError, TypeError, KeyError):
            q.update(state="unknown")
        s.lock()
        current = s.get("quote", qid)["data"]
        if current["state"] != "submitting":
            return {"state": current["state"]}
    else:
        require(q["state"] in ("submitting", "pending", "unknown"), "当前状态无需同步")
        ident = q.get("external") or b.submission_id
        require(ident and ident.isdigit(), "请提供服务商提交编号")
        client = provider()
        try:
            resp = httpx.get(
                f"{client.api_url}/api/submissions/{ident}",
                headers={"X-Auth-Token": client.api_key},
                timeout=10,
            )
            resp.raise_for_status()
            payload = resp.json()
            signers = payload["submitters"]
            require(
                str(payload["id"]) == ident
                and len(signers) == 1
                and signers[0]["external_id"] == b.number
                and signers[0]["email"] == snapshot["email"],
                "签署记录与 PI 不符",
            )
            state = {
                "completed": "signed",
                "declined": "declined",
                "expired": "expired",
            }.get(payload["status"], "pending")
            q.update(state=state, external=ident, checked_at=now().isoformat())
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
            require(False, "无法核实提供商状态", 502)
    s.update("quote", qid, q)
    s.log(aid, q["state"], number=b.number)
    s.db.commit()
    return {"state": q["state"]}
