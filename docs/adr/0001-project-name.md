# ADR 0001: Project name

- Status: Accepted (DECIDED by Tisha)
- Date: 2026-12-03
- Old name: Lead-to-Meeting Control Plane
- New name: Leadlift
- Tagline: AI lead follow-up that is approved, reversible and measured.

## Reason
"Lift" is the standard term for measured incremental impact, which is this project's differentiator. "Leadflow" was rejected because many lead-management products already use that name.

## What this means
- Titles and prose use "Leadlift".
- Python package, module, Docker, database and service names use `leadlift`.
- The GitHub repo is named `Leadlift`; the local folder will be `leadlift`.
- The HubSpot marker for created tasks and notes changes from `[cp:<id>]` to `[leadlift:<id>]`. No marker had been written to HubSpot yet. Whether marker lookup works is still UNVERIFIED (Phase 0).
- "Control plane" may be used only for the architecture idea, never as the product name.
