"""Approval API (JSON) and the plain-HTML approval page (ADR 0004)."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from leadlift.db.models import Proposal
from leadlift.governance.proposals import ApprovalError, decide, expire_due

router = APIRouter()
PAGE = Path(__file__).with_name("static") / "approvals.html"

HTTP_FOR = {
    "not_found": 404,
    "not_pending": 409,
    "stale_diff": 409,
    "expired": 409,
    "reason_required": 422,
    "blocked": 422,
    "bad_actor": 422,
}


class DecisionIn(BaseModel):
    actor: str = Field(min_length=1, max_length=100)
    diff_hash: str = Field(min_length=64, max_length=64)
    reason: str | None = Field(default=None, max_length=2000)


def _view(p: Proposal) -> dict[str, Any]:
    before = p.before_image or {}
    pd = p.policy_decision or {}
    return {
        "id": str(p.id),
        "lead_id": str(p.lead_id),
        "action_type": p.action_type,
        "target_object": p.target_object,
        "target_id": p.target_id,
        "changes": [
            {"property": k, "before": before.get(k), "after": v} for k, v in p.patch.items()
        ],
        "risk_tier": p.risk_tier,
        "needs_reason": p.risk_tier == "R2",
        "reasons": pd.get("reasons", []),
        "evidence": pd.get("evidence", []),
        "status": p.status,
        "diff_hash": p.diff_hash,
        "expires_at": p.expires_at.isoformat(),
        "created_at": p.created_at.isoformat(),
    }


@router.get("/proposals")
def list_proposals(request: Request, status: str = "proposed") -> list[dict[str, Any]]:
    with request.app.state.sf.begin() as s:
        expire_due(s)
        rows = s.execute(
            select(Proposal).where(Proposal.status == status).order_by(Proposal.created_at)
        ).scalars()
        return [_view(p) for p in rows]


@router.get("/proposals/{proposal_id}")
def get_proposal(request: Request, proposal_id: uuid.UUID) -> dict[str, Any]:
    with request.app.state.sf() as s:
        p = s.get(Proposal, proposal_id)
        if p is None:
            raise HTTPException(404, "no such proposal")
        return _view(p)


def _decide(request: Request, proposal_id: uuid.UUID, body: DecisionIn, approve: bool):
    s = request.app.state.sf()
    try:
        result = decide(
            s,
            proposal_id,
            approve=approve,
            actor=body.actor,
            diff_hash=body.diff_hash,
            reason=body.reason,
        )
        s.commit()
        return _view(result.proposal)
    except ApprovalError as exc:
        if exc.code == "expired":
            s.commit()  # keep the 'expired' status change and its audit row
        else:
            s.rollback()
        raise HTTPException(HTTP_FOR[exc.code], {"code": exc.code, "message": str(exc)}) from None
    finally:
        s.close()


@router.post("/proposals/{proposal_id}/approve")
def approve(request: Request, proposal_id: uuid.UUID, body: DecisionIn):
    return _decide(request, proposal_id, body, approve=True)


@router.post("/proposals/{proposal_id}/reject")
def reject(request: Request, proposal_id: uuid.UUID, body: DecisionIn):
    return _decide(request, proposal_id, body, approve=False)


@router.get("/", include_in_schema=False)
def home() -> RedirectResponse:
    return RedirectResponse("/ui/approvals")


@router.get("/ui/approvals", response_class=HTMLResponse)
def approvals_page() -> str:
    return PAGE.read_text(encoding="utf-8")
