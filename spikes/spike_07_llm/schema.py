"""Pydantic schema for one follow-up proposal (spike 7, throwaway).

Kept close to SPEC: the agent proposes ONE action; policy tiers it later
(note/task = R0, property write = R1/R2). Lengths are checked by Pydantic,
not by Gemini: the Gemini docs say minLength/maxLength are stripped from the
schema it enforces, so Pydantic is the real gate.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class FollowUpProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action_type: Literal["create_task", "create_note", "update_property"]
    subject: str = Field(min_length=3, max_length=120)
    body: str = Field(min_length=10, max_length=1500)
    reason: str = Field(min_length=10, max_length=500)
    confidence: float = Field(ge=0, le=1)
    property_name: Literal["jobtitle", "lifecyclestage"] | None = None
    property_value: str | None = None

    @model_validator(mode="after")
    def property_fields_match_action(self) -> "FollowUpProposal":
        is_update = self.action_type == "update_property"
        has_fields = self.property_name is not None and self.property_value is not None
        if is_update and not has_fields:
            raise ValueError("update_property needs property_name and property_value")
        if not is_update and (self.property_name is not None or self.property_value is not None):
            raise ValueError("property_name/property_value only allowed for update_property")
        return self


def json_schema() -> dict:
    """The JSON Schema we send to the provider."""
    return FollowUpProposal.model_json_schema()
