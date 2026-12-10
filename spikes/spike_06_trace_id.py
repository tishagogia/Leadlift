"""Spike 6: does objectWriteTraceId do anything useful for tracing writes?

Sends batch writes with objectWriteTraceId on each input, including one input with an
invalid value, and looks for the trace id in the success results and in the errors.

Run:  python spikes/spike_06_trace_id.py
"""

import json

from _hubspot import archive_contacts, client, get_token, run_id, show

token = get_token()
rid = run_id()
created: list[str] = []
findings: dict[str, object] = {}


def contains(body, needle: str) -> bool:
    return needle in json.dumps(body)


with client(token) as c:
    try:
        # A. Batch upsert by email, all valid.
        trace_a = [f"trace-{rid}-a{i}" for i in range(2)]
        resp = c.post("/crm/v3/objects/contacts/batch/upsert", json={"inputs": [
            {"idProperty": "email", "id": f"test+spike6a{i}-{rid}@example.com",
             "objectWriteTraceId": trace_a[i],
             "properties": {"firstname": f"Spike6A{i}", "lastname": "Synthetic"}}
            for i in range(2)]})
        body = show("A: batch upsert (valid)", resp, token)
        created += [r["id"] for r in (body or {}).get("results", []) if "id" in r]
        findings["A upsert status"] = resp.status_code
        findings["A trace ids echoed in success response"] = all(contains(body, t) for t in trace_a)

        # B. Batch upsert with one bad input (invalid enum value for lifecyclestage).
        trace_b = [f"trace-{rid}-b-good", f"trace-{rid}-b-bad"]
        resp = c.post("/crm/v3/objects/contacts/batch/upsert", json={"inputs": [
            {"idProperty": "email", "id": f"test+spike6b-good-{rid}@example.com",
             "objectWriteTraceId": trace_b[0], "properties": {"firstname": "Spike6Bgood"}},
            {"idProperty": "email", "id": f"test+spike6b-bad-{rid}@example.com",
             "objectWriteTraceId": trace_b[1], "properties": {"lifecyclestage": "not_a_real_stage"}},
        ]})
        body = show("B: batch upsert (one invalid input)", resp, token)
        created += [r["id"] for r in (body or {}).get("results", []) if "id" in r]
        findings["B upsert status"] = resp.status_code
        findings["B bad trace id appears in response"] = contains(body, trace_b[1])

        # C. Batch create with one bad input, same idea.
        trace_c = [f"trace-{rid}-c-good", f"trace-{rid}-c-bad"]
        resp = c.post("/crm/v3/objects/contacts/batch/create", json={"inputs": [
            {"objectWriteTraceId": trace_c[0], "properties": {
                "email": f"test+spike6c-good-{rid}@example.com", "firstname": "Spike6Cgood"}},
            {"objectWriteTraceId": trace_c[1], "properties": {
                "email": f"test+spike6c-bad-{rid}@example.com", "lifecyclestage": "not_a_real_stage"}},
        ]})
        body = show("C: batch create (one invalid input)", resp, token)
        created += [r["id"] for r in (body or {}).get("results", []) if "id" in r]
        findings["C create status"] = resp.status_code
        findings["C bad trace id appears in response"] = contains(body, trace_c[1])

        # D. Is the trace id stored anywhere readable on the contact? (history / properties)
        if created:
            resp = c.get(f"/crm/v3/objects/contacts/{created[0]}",
                         params={"propertiesWithHistory": "firstname"})
            body = show("D: read back first contact with history", resp, token)
            findings["D trace id visible on record"] = contains(body, trace_a[0]) or contains(body, trace_b[0])
    finally:
        archive_contacts(c, token, sorted(set(created)))

print("\n=== SPIKE 6 SUMMARY")
for k, v in findings.items():
    print(f"{k}: {v}")
