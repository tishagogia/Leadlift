"""CRM adapters: one protocol, a simulated CRM and the real HubSpot client."""

from leadlift.crm.base import (
    BadRequest,
    CreatedObject,
    CRMAdapter,
    CRMError,
    CRMRecord,
    HistoryEntry,
    NoteInput,
    NotFound,
    RateLimited,
    ServerError,
    TaskInput,
    UnknownOutcome,
    UpsertResult,
)

__all__ = [
    "BadRequest",
    "CRMAdapter",
    "CRMError",
    "CRMRecord",
    "CreatedObject",
    "HistoryEntry",
    "NoteInput",
    "NotFound",
    "RateLimited",
    "ServerError",
    "TaskInput",
    "UnknownOutcome",
    "UpsertResult",
]
