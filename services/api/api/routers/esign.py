"""V3.2 DocuSeal Sample Agreement / Proforma Invoice (PI) E-Sign API & Webhook Endpoints."""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import os
import uuid
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from b2b_core.config import get_settings
from b2b_core.database import get_db
from b2b_core.enums import (
    DraftStatus,
    ESignDocType,
    ESignDocumentStatus,
    Incoterm,
)
from b2b_core.icp_defaults import get_or_create_active_icp_config
from b2b_core.models import ESignDocument, EmailReply, Lead
from api.esign.calculator import LineItemInput, calculate_document_totals, check_sku_pricing_warnings
from b2b_core import policy
from api.esign.provider import get_esign_provider, is_mock_esign
from api.esign.renderer import generate_document_number, render_commercial_document_html
from api.esign.state_machine import process_esign_webhook
from api.schemas import (
    AttachSigningLinkIn,
    ESignDocumentCreateIn,
    SimulateDocuSealWebhookIn,
)

router = APIRouter(prefix="/api", tags=["esign-deals"])


def _doc_to_dict(
    doc: ESignDocument,
    *,
    include_html: bool = False,
    pricing_warnings: list[str] | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": str(doc.id),
        "lead_id": str(doc.lead_id),
        "reply_id": str(doc.reply_id) if doc.reply_id else None,
        "document_number": doc.document_number,
        "doc_type": doc.doc_type,
        "provider": doc.provider,
        "external_submission_id": doc.external_submission_id,
        "signing_url": doc.signing_url,
        "signed_pdf_url": doc.signed_pdf_url,
        "audit_log_url": doc.audit_log_url,
        "buyer_company": doc.buyer_company,
        "buyer_name": doc.buyer_name,
        "buyer_email": doc.buyer_email,
        "currency": doc.currency,
        "incoterm": doc.incoterm,
        "payment_terms": doc.payment_terms,
        "line_items": doc.line_items_json or [],
        "subtotal_amount": float(doc.subtotal_amount),
        "shipping_fee": float(doc.shipping_fee),
        "discount_amount": float(doc.discount_amount),
        "total_amount": float(doc.total_amount),
        "valid_until": doc.valid_until.isoformat() if doc.valid_until else None,
        "notes": doc.notes,
        "status": doc.status,
        "sent_at": doc.sent_at.isoformat() if doc.sent_at else None,
        "viewed_at": doc.viewed_at.isoformat() if doc.viewed_at else None,
        "completed_at": doc.completed_at.isoformat() if doc.completed_at else None,
        "declined_at": doc.declined_at.isoformat() if doc.declined_at else None,
        "decline_reason": doc.decline_reason,
        "created_at": doc.created_at.isoformat() if doc.created_at else None,
        "updated_at": doc.updated_at.isoformat() if doc.updated_at else None,
        "mock_esign": doc.provider == "mock",
    }
    if include_html:
        out["rendered_html"] = doc.rendered_html
    if pricing_warnings is not None:
        out["pricing_warnings"] = pricing_warnings
    return out


def _get_webhook_secret() -> str:
    return (os.getenv("DOCUSEAL_WEBHOOK_SECRET") or get_settings().docuseal_webhook_secret or "").strip()


def _verify_docuseal_webhook_auth(
    raw_body: bytes,
    x_docuseal_secret: str | None,
    x_webhook_secret: str | None,
    x_docuseal_signature: str | None,
    authorization: str | None,
) -> None:
    expected = _get_webhook_secret()
    if not expected:
        raise HTTPException(status_code=401, detail="DOCUSEAL_WEBHOOK_SECRET not configured")

    # 1. Direct shared secret header (X-Docuseal-Secret / X-Webhook-Secret / Authorization: Bearer)
    provided = x_docuseal_secret or x_webhook_secret
    if not provided and authorization and authorization.lower().startswith("bearer "):
        provided = authorization[7:].strip()

    if provided and hmac.compare_digest(provided.strip(), expected):
        return

    # 2. Optional HMAC-SHA256 signature header (X-Docuseal-Signature)
    if x_docuseal_signature:
        sig = x_docuseal_signature.strip()
        if sig.startswith("sha256="):
            sig = sig[7:]
        computed = hmac.new(expected.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        if hmac.compare_digest(sig.lower(), computed.lower()):
            return

    raise HTTPException(status_code=401, detail="Invalid or missing DocuSeal webhook secret")


@router.post("/esign/documents")
def create_esign_document(payload: ESignDocumentCreateIn, db: Session = Depends(get_db)):
    lead = db.get(Lead, payload.lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found")

    if payload.doc_type not in {d.value for d in ESignDocType}:
        raise HTTPException(status_code=400, detail=f"Invalid doc_type: {payload.doc_type}")
    if payload.incoterm not in {i.value for i in Incoterm}:
        raise HTTPException(status_code=400, detail=f"Invalid incoterm: {payload.incoterm}")

    icp_cfg = get_or_create_active_icp_config(db)

    # Strict Financial Red Line: ALWAYS recalculate every line total, subtotal, and grand total with Decimal!
    try:
        totals = calculate_document_totals(
            [
                LineItemInput(
                    sku_code=item.sku_code,
                    product_name=item.product_name,
                    qty=item.qty,
                    unit_price=item.unit_price,
                    lead_time_days=item.lead_time_days,
                )
                for item in payload.line_items
            ],
            shipping_fee=payload.shipping_fee,
            discount_amount=payload.discount_amount,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    pricing_warnings = check_sku_pricing_warnings(db, totals.line_items, payload.incoterm)

    buyer_company = (payload.buyer_company or lead.company_name).strip()
    buyer_name = (payload.buyer_name or "Purchasing Team").strip()
    buyer_email = (payload.buyer_email or lead.primary_email or "").strip().lower()
    if not buyer_email or "@" not in buyer_email:
        raise HTTPException(status_code=400, detail="A valid buyer_email is required to issue an e-sign document")

    default_terms = (
        icp_cfg.default_payment_terms_bulk
        if payload.doc_type == ESignDocType.FORMAL_PI.value
        else icp_cfg.default_payment_terms_sample
    )
    payment_terms = (payload.payment_terms or default_terms).strip()
    valid_until = payload.valid_until or (dt.date.today() + dt.timedelta(days=14))
    currency = (payload.currency or "USD").strip().upper()[:8]

    doc_number = generate_document_number(db, payload.doc_type)
    rendered_html = render_commercial_document_html(
        document_number=doc_number,
        doc_type=payload.doc_type,
        icp_config=icp_cfg,
        buyer_company=buyer_company,
        buyer_name=buyer_name,
        buyer_email=buyer_email,
        currency=currency,
        incoterm=payload.incoterm,
        payment_terms=payment_terms,
        totals=totals,
        valid_until=valid_until,
        notes=payload.notes,
    )

    operation=None
    if is_mock_esign():
        policy.require(policy.mode(db)[0]=="DEMO","Mock signing restricted to DEMO")
    if not is_mock_esign():
        approved=(lead,"esign",buyer_email,payload.model_dump(mode="json"))
        policy.allow_delivery(db,*approved)
        operation=policy.key("sign",*approved[1:])
        policy.claim(db,operation,"esign")
        policy.allow_delivery(db,*approved)
    provider = get_esign_provider()
    title = "Proforma Invoice" if payload.doc_type == ESignDocType.FORMAL_PI.value else "Sample Agreement"
    try:
        sub_res = provider.create_submission_from_html(
            document_number=doc_number,
            title=title,
            html_content=rendered_html,
            buyer_name=buyer_name,
            buyer_email=buyer_email,
            metadata={
                "lead_id": str(lead.id),
                "document_number": doc_number,
                "doc_type": payload.doc_type,
                "total_amount": f"{totals.total_amount:.2f}",
            },
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"E-Sign provider submission failed: {exc}") from exc

    doc = ESignDocument(
        lead_id=lead.id,
        reply_id=payload.reply_id,
        document_number=doc_number,
        doc_type=payload.doc_type,
        provider=sub_res.provider,
        external_submission_id=sub_res.external_submission_id,
        signing_url=sub_res.signing_url,
        buyer_company=buyer_company,
        buyer_name=buyer_name,
        buyer_email=buyer_email,
        currency=currency,
        incoterm=payload.incoterm,
        payment_terms=payment_terms,
        line_items_json=[li.to_json() for li in totals.line_items],
        subtotal_amount=totals.subtotal_amount,
        shipping_fee=totals.shipping_fee,
        discount_amount=totals.discount_amount,
        total_amount=totals.total_amount,
        valid_until=valid_until,
        notes=payload.notes,
        rendered_html=rendered_html,
        status=ESignDocumentStatus.SENT.value,
    )
    if operation:
        policy.finish(db,operation,"CONFIRMED")
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return _doc_to_dict(doc, include_html=True, pricing_warnings=pricing_warnings)


@router.get("/esign/documents")
def list_esign_documents(
    lead_id: uuid.UUID | None = Query(default=None),
    doc_type: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    stmt = select(ESignDocument).order_by(desc(ESignDocument.created_at)).limit(limit)
    if lead_id is not None:
        stmt = stmt.where(ESignDocument.lead_id == lead_id)
    if doc_type:
        stmt = stmt.where(ESignDocument.doc_type == doc_type)
    if status:
        stmt = stmt.where(ESignDocument.status == status)
    docs = db.execute(stmt).scalars().all()
    return [_doc_to_dict(d, include_html=False) for d in docs]


@router.get("/esign/documents/{doc_id}")
def get_esign_document(doc_id: uuid.UUID, db: Session = Depends(get_db)):
    doc = db.get(ESignDocument, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="E-Sign document not found")
    return _doc_to_dict(doc, include_html=True)


@router.post("/esign/documents/{doc_id}/void")
def void_esign_document(doc_id: uuid.UUID, db: Session = Depends(get_db)):
    doc = db.get(ESignDocument, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="E-Sign document not found")
    if doc.status == ESignDocumentStatus.COMPLETED.value:
        raise HTTPException(
            status_code=409,
            detail=f"Document {doc.document_number} is already COMPLETED and cannot be voided",
        )
    if doc.status == ESignDocumentStatus.VOIDED.value:
        return _doc_to_dict(doc)

    provider = get_esign_provider(force_mock=(doc.provider == "mock"))
    if doc.provider!="mock":
        policy.external(db,"esign")
        policy.require(provider.provider_name==doc.provider,"Provider not available")
    if not provider.void_submission(doc.external_submission_id):
        raise HTTPException(502,"Provider did not confirm cancellation")
    doc.status = ESignDocumentStatus.VOIDED.value
    db.commit()
    db.refresh(doc)
    return _doc_to_dict(doc)


@router.post("/replies/{reply_id}/attach-signing-link")
def attach_signing_link_to_reply_draft(
    reply_id: uuid.UUID,
    payload: AttachSigningLinkIn,
    db: Session = Depends(get_db),
):
    """Insert an issued Sample Agreement / PI summary & signing URL into an unsent reply draft (Human-in-the-loop)."""
    reply = db.get(EmailReply, reply_id)
    if reply is None:
        raise HTTPException(status_code=404, detail="Reply not found")
    if reply.draft_status in {"APPROVED_SENT","SIMULATED","UNKNOWN"}:
        raise HTTPException(status_code=409, detail="Reply draft has already been sent")

    doc = db.get(ESignDocument, payload.document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="E-Sign document not found")
    if doc.status in (ESignDocumentStatus.VOIDED.value, ESignDocumentStatus.EXPIRED.value):
        raise HTTPException(status_code=400, detail=f"Cannot attach a {doc.status} document")

    doc_label = "Proforma Invoice (PI)" if doc.doc_type == ESignDocType.FORMAL_PI.value else "Sample Agreement"
    sku_summary = ", ".join(
        f"{item.get('sku_code')} x{item.get('qty')}" for item in (doc.line_items_json or [])[:4]
    )
    snippet = (
        f"\n\n---\n"
        f"{doc_label} Ready for Electronic Signature ({doc.document_number}):\n"
        f"- Items: {sku_summary}\n"
        f"- Terms: {doc.incoterm} · Total: {doc.currency} {doc.total_amount:,.2f} (Valid until {doc.valid_until.isoformat()})\n"
        f"- Review & Sign Online: {doc.signing_url}\n"
    )

    existing_body = (reply.draft_body or "").rstrip()
    if doc.signing_url not in existing_body:
        reply.draft_body = (existing_body + snippet).strip()
    if not reply.draft_subject:
        reply.draft_subject = f"Re: {reply.subject} [{doc.document_number}]"
    reply.draft_status = DraftStatus.PENDING.value  # NEVER auto-send!
    if doc.reply_id is None:
        doc.reply_id = reply.id
    db.commit()
    db.refresh(reply)

    return {
        "reply_id": str(reply.id),
        "document_id": str(doc.id),
        "document_number": doc.document_number,
        "draft_subject": reply.draft_subject,
        "draft_body": reply.draft_body,
        "draft_status": reply.draft_status,
    }


@router.post("/webhooks/docuseal")
async def docuseal_webhook(
    request: Request,
    x_docuseal_secret: str | None = Header(default=None),
    x_webhook_secret: str | None = Header(default=None),
    x_docuseal_signature: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
):
    raw_body = await request.body()
    _verify_docuseal_webhook_auth(
        raw_body,
        x_docuseal_secret=x_docuseal_secret,
        x_webhook_secret=x_webhook_secret,
        x_docuseal_signature=x_docuseal_signature,
        authorization=authorization,
    )
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON payload") from exc

    return process_esign_webhook(db, payload)


@router.post("/dev/simulate-docuseal-webhook")
def simulate_docuseal_webhook(
    payload: SimulateDocuSealWebhookIn,
    db: Session = Depends(get_db),
):
    settings = get_settings()
    dev_enabled = (os.getenv("ENABLE_DEV_ENDPOINTS") or str(settings.enable_dev_endpoints)).lower() in (
        "true",
        "1",
        "yes",
    )
    if not dev_enabled or not is_mock_esign() or policy.mode(db)[0]!="DEMO":
        raise HTTPException(status_code=403, detail="Dev simulation endpoints are disabled")

    doc = db.get(ESignDocument, payload.document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="E-Sign document not found")

    policy.require(doc.provider=="mock","Only simulated documents may be used here")
    now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
    base_url = (os.getenv("ESIGN_PUBLIC_BASE_URL") or settings.esign_public_base_url or "http://localhost:3000").rstrip("/")
    simulated_payload: dict[str, Any] = {
        "event_type": payload.event_type,
        "event_id": payload.event_key or f"sim_{payload.event_type}_{doc.document_number}_{uuid.uuid4().hex[:8]}",
        "timestamp": now_iso,
        "data": {
            "submission_id": doc.external_submission_id,
            "document_number": doc.document_number,
            "signed_pdf_url": (
                payload.signed_pdf_url
                or f"{base_url}/api/esign/documents/{doc.id}?signed_mock=1"
                if payload.event_type == "form.completed"
                else None
            ),
            "audit_log_url": (
                f"{base_url}/deals?audit={doc.document_number}"
                if payload.event_type == "form.completed"
                else None
            ),
            "decline_reason": payload.decline_reason if payload.event_type == "form.declined" else None,
        },
    }
    return process_esign_webhook(db, simulated_payload)
