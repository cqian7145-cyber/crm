"""V3.2 DocuSeal / E-Sign abstraction, Decimal financial calculator, HTML renderer & webhook state machine."""

from api.esign.calculator import (
    ComputedLineItem,
    ComputedTotals,
    LineItemInput,
    calculate_document_totals,
    check_sku_pricing_warnings,
)
from api.esign.provider import (
    BaseESignProvider,
    DocuSealProvider,
    ESignSubmissionResult,
    MockESignProvider,
    NormalizedESignEvent,
    get_esign_provider,
    is_mock_esign,
)
from api.esign.renderer import generate_document_number, render_commercial_document_html
from api.esign.state_machine import cancel_pending_outreach_for_lead, process_esign_webhook

__all__ = [
    "LineItemInput",
    "ComputedLineItem",
    "ComputedTotals",
    "calculate_document_totals",
    "check_sku_pricing_warnings",
    "BaseESignProvider",
    "DocuSealProvider",
    "MockESignProvider",
    "ESignSubmissionResult",
    "NormalizedESignEvent",
    "get_esign_provider",
    "is_mock_esign",
    "generate_document_number",
    "render_commercial_document_html",
    "cancel_pending_outreach_for_lead",
    "process_esign_webhook",
]
