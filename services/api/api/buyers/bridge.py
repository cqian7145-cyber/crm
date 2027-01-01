"""Only server-generated legacy evidence may address a CRM lead."""

import os
from uuid import UUID

from b2b_core.models import AcquisitionTask, Lead
from sqlalchemy import select

from .research import licensed
from .store import require


def mapped(s):
    return s.m.workspace == os.getenv("BUYER_LEGACY_WORKSPACE")


def tasks(s):
    if not mapped(s):
        return []
    query = (
        select(AcquisitionTask)
        .where(
            AcquisitionTask.is_demo.is_(False),
            AcquisitionTask.status.in_(["COMPLETED", "PARTIAL_FAILED"]),
            AcquisitionTask.id.in_(
                select(Lead.task_id).where(
                    Lead.research_origin == "LIVE", Lead.is_demo.is_(False)
                )
            ),
        )
        .order_by(AcquisitionTask.created_at.desc())
        .limit(100)
    )
    return [
        dict(
            id=str(t.id),
            market=t.country_market,
            industry=t.target_industry,
            product=t.my_product,
        )
        for t in s.db.scalars(query)
        if licensed(t)
    ]


def leads(s, aid, *, write=False, safety=False):
    if not mapped(s):
        return []
    pairs = {
        (UUID(row["data"]["crm_lead"]), UUID(row["data"]["crm_task"]))
        for row in s.rows("evidence", account=aid)
        if row["data"].get("crm_lead")
    }
    if not pairs:
        return []
    query = (
        select(Lead)
        .where(Lead.id.in_([p[0] for p in pairs]), Lead.is_demo.is_(False))
        .order_by(Lead.id)
    )
    if write:
        query = query.with_for_update()
    return [
        lead
        for lead in s.db.scalars(query)
        if (lead.id, lead.task_id) in pairs
        and (
            safety
            or (
                lead.research_origin == "LIVE"
                and licensed(s.db.get(AcquisitionTask, lead.task_id))
            )
        )
    ]


def snapshot(s, aid):
    if s.m.role != "admin":
        return []
    return [
        dict(
            id=str(l.id),
            task=str(l.task_id),
            status=l.status,
            icp=l.icp_score,
            intent=l.intent_level,
            action=l.recommended_action,
            updated=l.updated_at.isoformat(),
        )
        for l in leads(s, aid)
    ]


def refuse(s, aid):
    for lead in leads(s, aid, write=True, safety=True):
        lead.status = "DISQUALIFIED"


def sync(s, aid, task, label, stage, due):
    s.admin()
    linked = leads(s, aid, write=True)
    require(linked, "没有可回写的有效 CRM 关联")
    note = f"[Buyer Studio {aid[:10]}/{task[:10]}] 匹配 {label} · 阶段 {stage} · 待办日期 {due or '无'}"
    for lead in linked:
        if note not in (lead.notes or "").splitlines():
            lead.notes = ((lead.notes or "") + "\n" + note).strip()
    s.log(aid, "crm_sync", task=task, note=f"已同步至 {len(linked)} 条 CRM 记录")
    s.db.commit()
    return {"synced": len(linked)}
