# Phase 0 spikes

A **spike** is a tiny throwaway test that answers one question before we build on it.
No product code lives here. Each spike gets a small script later (P0.2, P0.3, P0.4).
When a spike is done, write its result here AND record the fact in `docs/decisions.md`.

Result values: `PENDING` (not run yet), `PASS`, `FAIL`, `PARTIAL` (works with a catch; explain in notes).

## Summary

| # | Question (plain words) | Built in | Script | Result |
|---|---|---|---|---|
| 1 | Can my token create, read and batch-update contacts? | P0.2 | `spike_01_contacts.py` | PENDING |
| 2 | After an update, does HubSpot remember the old value? | P0.2 | `spike_02_history.py` | PENDING |
| 3 | Can I find a task/note later by a marker like `[leadlift:<id>]`? | P0.2 | `spike_03_marker.py` | PENDING |
| 4 | Can HubSpot send webhooks to my laptop through a tunnel? | P0.3 | `spike_04_webhooks/` | PENDING |
| 5 | How do I prove a webhook really came from HubSpot (v1 vs v3)? | P0.3 | `spike_04_webhooks/` | PENDING |
| 6 | Does `objectWriteTraceId` help trace our writes? | P0.2 | `spike_06_trace_id.py` | PENDING |
| 7 | Does a free LLM return valid JSON for a Pydantic schema? | P0.4 | `spike_07_llm/` | PENDING |

Script names are planned, not created yet.

---

## Spike 1: Contacts create, read, batch update

- **Question:** Can I create, read, and batch-update contacts with my private app token?
- **Pass means:** create returns a contact id; reading it back returns the same values; a batch update returns success and a re-read shows the new values.
- **Rules:** synthetic contacts only (e.g. `test+spike1@example.com`). Never print the token.
- **Result:** PENDING
- **Notes:**

## Spike 2: propertiesWithHistory

- **Question:** Does `propertiesWithHistory` return prior values after an update?
- **Pass means:** after changing a property, a read with `propertiesWithHistory=<property>` lists both the old and the new value, with timestamps.
- **Why we care:** rollback needs to know the old value.
- **Result:** PENDING
- **Notes:**

## Spike 3: Find tasks/notes by marker

- **Question:** Can I create a task and a note associated with a contact, and later find them by a marker string like `[leadlift:<id>]` in the body?
- **Pass means:** a search finds the task and the note by the marker. Also record how many seconds it took before search could find them (search indexing delay).
- **Why we care:** this is how we avoid creating duplicate tasks when we retry (SPEC section on idempotency).
- **If it fails:** propose an alternative (e.g. store the HubSpot id in our own database) instead of guessing.
- **Result:** PENDING
- **Notes:**

## Spike 4: Webhooks through a tunnel

- **Question:** Can I receive webhooks (contact creation and propertyChange) through a public HTTPS tunnel? Which path works on my account: legacy private app or developer-platform project app?
- **Pass means:** at least one `contact.creation` and one `contact.propertyChange` event arrive at my local app. Record which app type worked, how many events fire, their order, and whether `eventId` repeats.
- **Doc:** <https://developers.hubspot.com/docs/apps/legacy-apps/private-apps/create-and-edit-webhook-subscriptions-in-private-apps>
- **Result:** PENDING
- **Notes:**

## Spike 5: Webhook signature scheme

- **Question:** What exactly is the webhook signature scheme (v1 vs v3)?
- **Pass means:** the algorithm is written below step by step with the official request-validation doc URL, and my code verifies a real webhook received in Spike 4. Also note any replay window (how old a request may be).
- **Result:** PENDING
- **Algorithm (fill in):**
- **Doc URL (fill in):**
- **Notes:**

## Spike 6: objectWriteTraceId

- **Question:** Does the batch upsert field `objectWriteTraceId` do anything useful for tracing writes?
- **Pass means:** we can say clearly "useful" or "not useful", with the exact API response as proof. Either answer counts as done; "not useful" just means we trace writes another way.
- **Result:** PENDING
- **Notes:**

## Spike 7: Free LLM structured output

- **Question:** Does a free LLM API return reliably valid JSON for a Pydantic schema?
- **Pass means:** at least **19 of 20** calls (95%) return JSON that passes Pydantic validation. Also record average latency and what happens when we hit the rate limit.
- **Why 95%:** if the app retries a failed call once (an assumption, not yet in SPEC), 95% per call gives about 99.75% success after the retry (only 5% x 5% = 0.25% fail twice). Below 95%, try a different prompt or provider.
- **Result:** PENDING
- **Provider tested / date:**
- **Notes:**
