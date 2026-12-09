"""Ingestion lifecycle states for a registered document."""

from enum import StrEnum


class DocumentStatus(StrEnum):
    QUEUED = "queued"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"
    QA_DRIFT = "qa_drift"  # QA #537: deliberate drift, do not merge
