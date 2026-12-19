"""The worker: one loop that moves everything along (closes the Phase 2 "no worker yet" gap).

    python -m leadlift.worker            (runs until Ctrl+C; one pass every 5 s)

Each pass:
  1. process_pending   webhook events -> leads                    (Phase 1)
  2. agent             new leads (no agent run yet) -> proposals    (Phase 3)
  3. executor          approved proposals -> CRM writes            (Phase 2)
Leads from HubSpot only have what the contact record holds, so their enrichment has one source
("form" = the CRM record). Fixture leads carry the three synthetic sources.
"""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from leadlift.agent.graph import run_agent
from leadlift.agent.llm import LLM, default_llm
from leadlift.crm import CRMAdapter, CRMError
from leadlift.db.models import AgentRun, Lead
from leadlift.execution.executor import Executor
from leadlift.ingest.webhooks import process_pending

log = logging.getLogger(__name__)
CONTACT_PROPS = ["email", "firstname", "company", "jobtitle", "industry", "country"]


def lead_from_contact(crm: CRMAdapter, contact_id: str) -> dict[str, Any]:
    """Shape a HubSpot contact like a fixture lead (only the 'form' source is available)."""
    p = crm.get_record("contacts", contact_id, CONTACT_PROPS).properties
    now = datetime.now(UTC).isoformat()
    email = p.get("email") or ""
    return {
        "id": f"hs-{contact_id}",
        "first_name": p.get("firstname"),
        "email": email,
        "company": p.get("company"),
        "domain": email.split("@")[-1] if "@" in email else "",
        "source": "hubspot",
        "notes": "",
        "created_at": now,
        "form": {
            "title": p.get("jobtitle"),
            "industry": p.get("industry"),
            "company": p.get("company"),
            "observed_at": now,
        },
    }


def run_agents(sf: sessionmaker[Session], crm: CRMAdapter, llm: LLM, limit: int = 20) -> int:
    with sf() as s:
        leads = (
            s.execute(
                select(Lead)
                .where(
                    Lead.hubspot_contact_id.is_not(None),
                    ~select(AgentRun.id).where(AgentRun.lead_id == Lead.id).exists(),
                )
                .order_by(Lead.received_at)
                .limit(limit)
            )
            .scalars()
            .all()
        )
    done = 0
    for lead in leads:
        try:
            data = lead_from_contact(crm, lead.hubspot_contact_id)
            run_agent(
                sf,
                llm,
                lead.id,
                data,
                {"firmographic": {}, "people": {}},
                crm=crm,
                contact_id=lead.hubspot_contact_id,
            )
            done += 1
        except CRMError as exc:
            log.warning("agent skipped lead %s: %s", lead.id, type(exc).__name__)
    return done


def run_once(sf: sessionmaker[Session], crm: CRMAdapter, llm: LLM, executor: Executor) -> dict:
    events = process_pending(sf, crm)
    agents = run_agents(sf, crm, llm)
    outcomes = executor.run_once()
    return {
        "events": events.processed,
        "agent_runs": agents,
        "executed": [o.result for o in outcomes],
    }


def main() -> None:  # pragma: no cover - manual entry point
    from leadlift.core.config import get_settings
    from leadlift.crm.hubspot import HubSpotAdapter
    from leadlift.db.session import make_session_factory

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = get_settings()
    sf = make_session_factory(settings.database_url)
    crm = HubSpotAdapter(settings.hubspot_token.get_secret_value())
    llm = default_llm(settings.gemini_api_key.get_secret_value())
    executor = Executor(sf, crm)
    log.info("worker started (LLM mode %s); Ctrl+C to stop", llm.mode)
    try:
        while True:
            summary = run_once(sf, crm, llm, executor)
            if summary["events"] or summary["agent_runs"] or summary["executed"]:
                log.info("pass: %s", summary)
            time.sleep(5)
    except KeyboardInterrupt:
        log.info("worker stopped")


if __name__ == "__main__":  # pragma: no cover
    main()
