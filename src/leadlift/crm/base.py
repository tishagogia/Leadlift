"""The CRM adapter contract: typed inputs/outputs, errors, and the CRMAdapter protocol.

Everything above this layer (ingest, executor, rollback) talks only to CRMAdapter, so the
same code runs against SimCRM (tests, simulation) and HubSpotAdapter (real test account).
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Protocol

from pydantic import BaseModel, Field, model_validator

ObjectType = Literal["contacts", "tasks", "notes"]
BODY_PROPERTY = {"tasks": "hs_task_body", "notes": "hs_note_body"}

# HubSpot lifecycle stages in order (default pipeline). Spike 2: moving BACKWARDS is a silent
# no-op (HTTP 200, value unchanged); clearing to "" first, then setting, works.
LIFECYCLE_ORDER = (
    "subscriber",
    "lead",
    "marketingqualifiedlead",
    "salesqualifiedlead",
    "opportunity",
    "customer",
    "evangelist",
    "other",
)


class CRMRecord(BaseModel):
    object_type: ObjectType
    id: str
    properties: dict[str, str | None]


class UpsertResult(BaseModel):
    id: str
    created: bool


class CreatedObject(BaseModel):
    object_type: ObjectType
    id: str


class HistoryEntry(BaseModel):
    value: str | None
    timestamp: datetime
    source_type: str | None = None
    source_id: str | None = None


class _Engagement(BaseModel):
    contact_id: str
    body: str = Field(min_length=1, max_length=5000)
    marker: str = Field(pattern=r"^\[leadlift:[A-Za-z0-9-]+\]$")
    timestamp: datetime

    @model_validator(mode="after")
    def _marker_in_body(self):
        # ADR 0003: every object we create carries our marker, so we can recognise it later.
        if self.marker not in self.body:
            self.body = f"{self.body}\n\n{self.marker}"
        return self


class TaskInput(_Engagement):
    subject: str = Field(min_length=1, max_length=255)


class NoteInput(_Engagement):
    pass


class CRMError(Exception):
    """Base class. Messages never contain tokens."""


class NotFound(CRMError):
    pass


class BadRequest(CRMError):
    def __init__(self, status: int, detail: str):
        super().__init__(f"HTTP {status}: {detail}")
        self.status = status


class RateLimited(CRMError):
    """429 after all retries. Assumed to mean nothing was written (UNVERIFIED, ADR 0003)."""

    def __init__(self, retry_after: float | None = None):
        super().__init__(f"rate limited (retry after {retry_after})")
        self.retry_after = retry_after


class ServerError(CRMError):
    """5xx or network error on an idempotent call, after all retries. Safe to retry later."""


class UnknownOutcome(CRMError):
    """5xx/timeout on a NON-idempotent create: the object may or may not exist.

    ADR 0003: do not retry at once; wait past the search-indexing delay, look for the marker.
    """


class CRMAdapter(Protocol):
    def get_record(
        self, object_type: ObjectType, record_id: str, properties: list[str]
    ) -> CRMRecord: ...

    def upsert_contact(self, email: str, properties: dict[str, str]) -> UpsertResult: ...

    def create_task(self, task: TaskInput) -> CreatedObject: ...

    def create_note(self, note: NoteInput) -> CreatedObject: ...

    def update_properties(
        self, object_type: ObjectType, record_id: str, properties: dict[str, str]
    ) -> CRMRecord: ...

    def archive_object(self, object_type: ObjectType, record_id: str) -> None: ...

    def read_history(
        self, object_type: ObjectType, record_id: str, properties: list[str]
    ) -> dict[str, list[HistoryEntry]]: ...

    def find_by_marker(self, object_type: ObjectType, marker: str) -> list[str]:
        """Ids of tasks/notes whose body contains the marker. Uses CRM SEARCH, which lags:
        new objects appear only after ~7 s (Spike 3). Never use it for a quick retry check."""
        ...
