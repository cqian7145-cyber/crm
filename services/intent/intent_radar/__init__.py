"""V2.2 Intent Signal Radar: RSS/Mock scanner, AI buyer-intent scorer, and signal-to-lead promotion."""

from intent_radar.service import (
    RawSignalInput,
    ingest_intent_signals,
    promote_signal_to_lead,
    scan_intent_feed,
)

__all__ = [
    "RawSignalInput",
    "ingest_intent_signals",
    "promote_signal_to_lead",
    "scan_intent_feed",
]
