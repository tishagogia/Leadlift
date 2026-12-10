"""Spike 1: can the token create, read and batch-update contacts?

Run:  python spikes/spike_01_contacts.py
Synthetic contacts only; they are archived at the end.
"""

from _hubspot import archive_contacts, client, get_token, run_id, show

token = get_token()
rid = run_id()
created: list[str] = []
results: dict[str, bool] = {}

with client(token) as c:
    try:
        # 1. Create two synthetic contacts (one by one, to see the single-create response).
        for suffix in ("a", "b"):
            resp = c.post(
                "/crm/v3/objects/contacts",
                json={"properties": {
                    "email": f"test+spike1{suffix}-{rid}@example.com",
                    "firstname": f"Spike1{suffix.upper()}",
                    "lastname": "Synthetic",
                    "jobtitle": "before",
                }},
            )
            body = show(f"create contact {suffix}", resp, token)
            if resp.status_code == 201:
                created.append(body["id"])
        results["create"] = len(created) == 2

        # 2. Read each back and compare.
        ok = True
        for cid in created:
            resp = c.get(f"/crm/v3/objects/contacts/{cid}", params={"properties": "email,jobtitle"})
            body = show(f"read contact {cid}", resp, token)
            ok = ok and resp.status_code == 200 and body["properties"]["jobtitle"] == "before"
        results["read"] = ok and bool(created)

        # 3. Batch update both.
        resp = c.post(
            "/crm/v3/objects/contacts/batch/update",
            json={"inputs": [{"id": cid, "properties": {"jobtitle": "after"}} for cid in created]},
        )
        show("batch update", resp, token)
        results["batch_update_status"] = resp.status_code == 200

        # 4. Re-read with batch read to confirm.
        resp = c.post(
            "/crm/v3/objects/contacts/batch/read",
            json={"properties": ["jobtitle"], "inputs": [{"id": cid} for cid in created]},
        )
        body = show("batch read after update", resp, token)
        results["reread_shows_new_value"] = resp.status_code == 200 and all(
            r["properties"]["jobtitle"] == "after" for r in body.get("results", [])
        ) and len(body.get("results", [])) == len(created) > 0
    finally:
        archive_contacts(c, token, created)

print("\n=== SPIKE 1 SUMMARY")
for k, v in results.items():
    print(f"{k}: {'PASS' if v else 'FAIL'}")
print("OVERALL:", "PASS" if results and all(results.values()) else "FAIL")
