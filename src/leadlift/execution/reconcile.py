"""Audit reconciliation (SPEC section 4): does HubSpot's own history agree with our audit log?

For every property write we logged (audit "proposal.applied" with `written` values on a contact):
  - NOT LANDED: HubSpot's history has no entry with that value from OUR app
    -> we think we changed something that HubSpot never recorded.
  - EXTERNAL CHANGE: HubSpot's history has a newer entry for that property from someone else
    (a rep in the UI, another integration) -> a change Leadlift did not make.

Only HubSpot's own timestamps are compared with each other (never our clock vs theirs).
Our app is recognised by sourceId (Spike 2: our app's writes carry sourceId 65796773).
Known limit: if we wrote the same value twice, we can't tell which write a history entry is.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from leadlift.crm import CRMAdapter, NotFound
from leadlift.db.models import AuditLog


@dataclass
class Finding:
    kind: str  # not_landed | external_change | record_missing
    contact_id: str
    property: str
    detail: str
    audit_id: int | None = None

    def text(self) -> str:
        label = {
            "not_landed": "LOGGED BUT NOT IN HUBSPOT",
            "external_change": "CHANGED BY SOMEONE ELSE",
            "record_missing": "RECORD GONE",
        }[self.kind]
        return f"{label:<26} contacts/{self.contact_id} {self.property}: {self.detail}"


@dataclass
class Report:
    checked_writes: int = 0
    findings: list[Finding] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.findings

    def text(self) -> str:
        lines = [
            f"Checked {self.checked_writes} logged writes: "
            + ("all match HubSpot." if self.ok else f"{len(self.findings)} finding(s).")
        ]
        lines += ["  " + f.text() for f in self.findings]
        return "\n".join(lines)


def reconcile(session: Session, crm: CRMAdapter, our_source_ids: set[str]) -> Report:
    report = Report()
    rows = session.execute(
        select(AuditLog).where(AuditLog.event_type == "proposal.applied").order_by(AuditLog.id)
    ).scalars()
    # contact -> property -> [(written value, audit id)], in the order we wrote them
    writes: dict[str, dict[str, list[tuple[str, int]]]] = defaultdict(lambda: defaultdict(list))
    for row in rows:
        target = row.payload.get("target") or []
        written = row.payload.get("written") or {}
        if len(target) == 2 and target[0] == "contacts" and written:
            for prop, value in written.items():
                writes[str(target[1])][prop].append(("" if value is None else str(value), row.id))

    for contact_id, props in writes.items():
        try:
            history = crm.read_history("contacts", contact_id, list(props))
        except NotFound:
            for prop, items in props.items():
                report.checked_writes += len(items)
                report.findings.append(
                    Finding("record_missing", contact_id, prop, "contact no longer exists")
                )
            continue
        for prop, items in props.items():
            entries = history.get(prop, [])  # newest first
            ours = [e for e in entries if (e.source_id or "") in our_source_ids]
            last_ours = None
            for value, audit_id in items:
                report.checked_writes += 1
                match = [e for e in ours if (e.value or "") == value]
                if not match:
                    report.findings.append(
                        Finding(
                            "not_landed",
                            contact_id,
                            prop,
                            f"we logged '{value}' but HubSpot has no such write from our app",
                            audit_id,
                        )
                    )
                elif last_ours is None or match[0].timestamp > last_ours.timestamp:
                    last_ours = match[0]
            if last_ours is not None:
                for e in entries:
                    if (
                        e.timestamp > last_ours.timestamp
                        and (e.source_id or "") not in our_source_ids
                    ):
                        report.findings.append(
                            Finding(
                                "external_change",
                                contact_id,
                                prop,
                                f"'{last_ours.value}' -> '{e.value}' by {e.source_type or '?'}"
                                f" ({e.source_id or 'unknown source'})"
                                f" at {e.timestamp.isoformat()}",
                            )
                        )
    return report
