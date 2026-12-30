"""V3.1 BYOK cost-ordered waterfall decision-maker enrichment package."""

from enricher.waterfall.base import (
    ROLE_PREFIXES,
    BaseContactProvider,
    ContactCandidate,
    ProviderLookupResult,
    WaterfallRunResult,
    WaterfallStepTrace,
    classify_role_category,
    compute_cache_key,
    is_role_email,
    normalize_domain,
)
from enricher.waterfall.orchestrator import (
    LocalMockEmailVerifierClient,
    get_enrichment_cost_stats,
    run_waterfall_for_lead,
    should_auto_run_waterfall,
)

__all__ = [
    "ROLE_PREFIXES",
    "BaseContactProvider",
    "ContactCandidate",
    "ProviderLookupResult",
    "WaterfallRunResult",
    "WaterfallStepTrace",
    "classify_role_category",
    "compute_cache_key",
    "is_role_email",
    "normalize_domain",
    "LocalMockEmailVerifierClient",
    "get_enrichment_cost_stats",
    "run_waterfall_for_lead",
    "should_auto_run_waterfall",
]
