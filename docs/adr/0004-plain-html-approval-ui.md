# ADR 0004: The approval page is plain HTML served by FastAPI, not React + Vite

- Status: **Accepted** (DECIDED by Tisha, 2026-12-19)
- Date: 2026-12-19
- Changes: SPEC "Stack" (React + Vite) and the Phase 2 playbook P2.3 ("a minimal React UI"). Nothing else.

## Problem (plain words)
The SPEC planned the approval screen in React, built with Vite. That needs a `node_modules` folder (estimated 30-60 MB, not measured) and a second build tool. Tisha wants the project to stay small on disk and free, and the screen is small: a list of proposals with Approve/Reject buttons.

## Options
1. **React + Vite (SPEC).** Popular CV keyword. Extra disk space, a separate dev server, a build step.
2. **One plain HTML file with a little JavaScript, served by our FastAPI app (chosen).** 0 MB extra, no build step, one process. Less "framework" on the CV.

## Decision: option 2
- `src/leadlift/api/static/approvals.html` is served at `GET /ui/approvals`. It calls the same JSON API a React app would use (`/proposals`, `/proposals/{id}/approve`, `/proposals/{id}/reject`).
- All text from the database is inserted with `textContent`, never `innerHTML`, so a proposal can't inject script into the page.
- The JSON API stays the real contract. A React UI could be added later (for example in Phase 6) without changing the backend.

## What this means
- No Node.js needed to run Leadlift.
- The interesting parts for interviews (diff-bound approval, expiry, policy reasons, audit) are in the API and are the same either way.
- Known gap (as in the SPEC): no login yet. The approver types a name, which is stored as `actor`. Multi-user auth stays postponed.
