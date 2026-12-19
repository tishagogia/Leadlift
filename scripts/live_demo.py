"""Phase 2 live demo on the HubSpot TEST account (synthetic contact only), step by step.

Before running, in another terminal start the app:
    .venv\\Scripts\\python -m uvicorn leadlift.api.app:app --port 8000
Then:
    .venv\\Scripts\\python scripts/live_demo.py

What happens (you press Enter between steps):
  1. creates a fake contact in HubSpot (job title "Engineer") and a proposal: -> "CTO"
  2. you APPROVE it on http://127.0.0.1:8000/ui/approvals
  3. the executor writes it to HubSpot and reads it back
  4. rollback: dry run, then the real undo -> back to "Engineer"
  5. a second proposal; you approve it, then EDIT the job title in HubSpot yourself
  6. the executor sees your edit -> conflict, your value is kept
  7. reconciliation: our audit log vs HubSpot's history (your edit shows up)
  8. optional clean-up: archive the fake contact
"""

from __future__ import annotations

import sys
import time
import uuid
from datetime import UTC, datetime

from sqlalchemy import select

from leadlift.audit import verify_chain
from leadlift.core.config import get_settings
from leadlift.crm import NotFound
from leadlift.crm.hubspot import HubSpotAdapter
from leadlift.db.models import Lead, Proposal
from leadlift.db.session import make_session_factory
from leadlift.execution.executor import Executor
from leadlift.execution.reconcile import reconcile
from leadlift.execution.rollback import dry_run, request_rollback
from leadlift.governance.proposals import create_proposal, decide
from leadlift.governance.states import transition
from leadlift.ingest.webhooks import email_hash

PAGE = "http://127.0.0.1:8000/ui/approvals"  # http://127.0.0.1:8000 works too


def say(text: str) -> None:
    print(f"\n=== {text}")


def wait(text: str) -> None:
    input(f"\n>>> {text}\n    (press Enter when done) ")


def propose(sf, crm, lead_id, cid, new_title, evidence):
    before = crm.get_record("contacts", cid, ["jobtitle"]).properties
    with sf.begin() as s:
        p = create_proposal(
            s,
            lead_id=lead_id,
            action_type="update_properties",
            target_object="contacts",
            target_id=cid,
            patch={"jobtitle": new_title},
            before_image=before,
            evidence=evidence,
        )
        return p.id


def wait_for_approval(sf, pid, text: str) -> bool:
    """Keep asking until the proposal is approved; stop only if it was rejected or expired."""
    print(f"\n>>> {text}\n    Page: {PAGE}  (it refreshes itself every 5 s)")
    while True:
        input("    (press Enter after clicking Approve) ")
        st = status(sf, pid)
        if st == "approved":
            print("    approved, thank you.")
            return True
        if st != "proposed":
            print(f"    the proposal is '{st}', so the demo stops here. Run the script again.")
            return False
        print(
            "    not approved yet. Check the card is on the page, click Approve, then press Enter."
        )


def undo_leftover_writes(sf, crm, ex) -> None:
    """An earlier demo may have stopped after writing to HubSpot. Offer YOU the undo: the
    rollback is recorded with your name as the approver, so it must be your decision."""
    with sf() as s:
        rows = s.execute(
            select(Proposal, Lead)
            .join(Lead, Lead.id == Proposal.lead_id)
            .where(
                Lead.source == "demo",
                Proposal.status == "applied",
                Proposal.action_type != "rollback",
            )
        ).all()
    for p, lead in rows:
        print(f"    earlier demo left contact {lead.hubspot_contact_id} with {p.patch} (applied)")
        name = input(
            "    Undo it now? Type your name to approve the rollback, or press Enter to skip: "
        ).strip()
        if not name:
            continue
        with sf.begin() as s:
            comp = request_rollback(s, p.id, actor=name, reason="undo leftover from earlier demo")
        out = run_executor(ex, comp.id)
        print(
            f"    rollback: {out.result if out else 'nothing'}; HubSpot now: "
            f"{crm.get_record('contacts', lead.hubspot_contact_id, list(p.patch)).properties}"
        )
        crm.archive_object("contacts", lead.hubspot_contact_id)
        print(f"    archived fake contact {lead.hubspot_contact_id}")


def tidy_unfinished_runs(sf, crm) -> None:
    """A demo that stopped half-way leaves a pending proposal and a fake contact. Close both."""
    with sf.begin() as s:
        rows = s.execute(
            select(Proposal, Lead)
            .join(Lead, Lead.id == Proposal.lead_id)
            .where(Lead.source == "demo", Proposal.status.in_(("proposed", "approved")))
        ).all()
        contacts = set()
        for p, lead in rows:
            if p.status == "proposed":
                decide(
                    s,
                    p.id,
                    approve=False,
                    actor="live_demo",
                    diff_hash=p.diff_hash,
                    reason="unfinished earlier demo run, closed automatically",
                )
            else:
                transition(
                    s,
                    p,
                    "expired",
                    actor_type="system",
                    actor_id="live_demo",
                    reason="unfinished earlier demo run, closed automatically",
                )
            contacts.add(lead.hubspot_contact_id)
    for cid in contacts - {None}:
        try:
            crm.archive_object("contacts", cid)
        except NotFound:
            pass
    if rows:
        print(
            f"    tidied an earlier unfinished demo: closed {len(rows)} proposal(s), "
            f"archived {len(contacts - {None})} fake contact(s)"
        )


def status(sf, pid):
    with sf() as s:
        return s.get(Proposal, pid).status


def run_executor(ex, pid, tries=5):
    for _ in range(tries):
        for o in ex.run_once():
            if o.proposal_id == pid:
                return o
        time.sleep(2)
    return None


def main() -> int:
    settings = get_settings()
    token = settings.hubspot_token.get_secret_value()
    if not token:
        print("HUBSPOT_TOKEN missing in .env")
        return 1
    sf = make_session_factory(settings.database_url)
    crm = HubSpotAdapter(token)
    ex = Executor(sf, crm)

    say("Step 0: check for an unfinished earlier demo")
    tidy_unfinished_runs(sf, crm)
    undo_leftover_writes(sf, crm, ex)

    say("Step 1: create a fake contact in the HubSpot TEST account")
    email = f"test+leadlift-demo-{uuid.uuid4().hex[:8]}@example.com"
    cid = crm.upsert_contact(
        email, {"firstname": "Demo", "lastname": "Synthetic", "jobtitle": "Engineer"}
    ).id
    print(f"    contact {cid} ({email}), job title 'Engineer'")
    with sf.begin() as s:
        lead = Lead(
            email_hash=email_hash(email),
            source="demo",
            received_at=datetime.now(UTC),
            hubspot_contact_id=cid,
        )
        s.add(lead)
        s.flush()
        lead_id = lead.id
    p1 = propose(sf, crm, lead_id, cid, "CTO", ["Demo: LinkedIn says CTO (synthetic)"])
    print(f"    proposal {str(p1)[:8]}: job title 'Engineer' -> 'CTO' (R1, waits for a human)")

    if not wait_for_approval(
        sf,
        p1,
        "Step 2: on the approval page, type your name at the top and "
        "click APPROVE on the card (Job title: Engineer -> CTO)",
    ):
        return 1

    say("Step 3: the executor writes to HubSpot and reads it back")
    out = run_executor(ex, p1)
    print(f"    result: {out.result if out else 'nothing'}")
    print(f"    HubSpot now says: {crm.get_record('contacts', cid, ['jobtitle']).properties}")
    hist = crm.read_history("contacts", cid, ["jobtitle"])["jobtitle"]
    our_source = hist[0].source_id if hist else None
    print(f"    newest history entry came from sourceId {our_source} (this is our app)")

    say("Step 4a: rollback DRY RUN (changes nothing)")
    with sf.begin() as s:
        print("    " + dry_run(s, crm, p1).text())
    name = ""
    while not name:
        name = input(
            "\n>>> Step 4b: really undo it (job title back to 'Engineer')?\n"
            "    Type your name to approve the rollback: "
        ).strip()
    with sf.begin() as s:
        comp = request_rollback(s, p1, actor=name, reason="live demo rollback").id
    out = run_executor(ex, comp)
    print(
        f"    rollback result: {out.result if out else 'nothing'}; original is now "
        f"'{status(sf, p1)}'"
    )
    print(f"    HubSpot now says: {crm.get_record('contacts', cid, ['jobtitle']).properties}")

    say("Step 5: a second proposal: 'Engineer' -> 'Head of Sales'")
    p2 = propose(sf, crm, lead_id, cid, "Head of Sales", ["Demo: second suggestion"])
    if not wait_for_approval(sf, p2, "Approve the new card (Engineer -> Head of Sales)"):
        return 1
    wait(
        f"Now open contact {cid} in the HubSpot test account and change Job title to anything "
        "you like (for example 'Founder'). Save it"
    )

    say("Step 6: the executor checks HubSpot before writing")
    out = run_executor(ex, p2)
    print(f"    result: {out.result if out else 'nothing'} {out.conflict_fields if out else ''}")
    print(
        f"    HubSpot still says: {crm.get_record('contacts', cid, ['jobtitle']).properties}"
        "  <- your edit was NOT overwritten"
    )

    say("Step 7: reconciliation (our audit log vs HubSpot history)")
    with sf() as s:
        print(
            "    "
            + reconcile(s, crm, {our_source} if our_source else set())
            .text()
            .replace("\n", "\n    ")
        )
        print(f"    audit chain intact: {verify_chain(s).ok}")

    answer = input("\n>>> Step 8: archive the fake contact in HubSpot now? [Y/n] ").strip().lower()
    if answer in ("", "y", "yes"):
        crm.archive_object("contacts", cid)
        print("    archived.")
    with sf() as s:
        n = len(s.execute(select(Proposal).where(Proposal.lead_id == lead_id)).all())
    print(f"\nDone. {n} proposals for this demo lead are in the local database (with audit rows).")
    crm.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
