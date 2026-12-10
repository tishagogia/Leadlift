"""Spike 2: does propertiesWithHistory return prior values after an update?

Also checks a rollback question: can we set a property back to its old value
(jobtitle: free text; lifecyclestage: a pipeline that may refuse moving backwards)?

Run:  python spikes/spike_02_history.py
"""

import time

from _hubspot import archive_contacts, client, get_token, run_id, show

token = get_token()
rid = run_id()
created: list[str] = []
results: dict[str, bool] = {}
PROPS = "jobtitle,lifecyclestage"

with client(token) as c:
    try:
        resp = c.post(
            "/crm/v3/objects/contacts",
            json={"properties": {
                "email": f"test+spike2-{rid}@example.com",
                "firstname": "Spike2",
                "lastname": "Synthetic",
                "jobtitle": "v1",
                "lifecyclestage": "lead",
            }},
        )
        body = show("create", resp, token)
        cid = body["id"]
        created.append(cid)

        time.sleep(1)
        resp = c.patch(f"/crm/v3/objects/contacts/{cid}", json={"properties": {
            "jobtitle": "v2", "lifecyclestage": "marketingqualifiedlead"}})
        show("update to v2 / MQL", resp, token)

        time.sleep(1)
        resp = c.get(f"/crm/v3/objects/contacts/{cid}", params={"propertiesWithHistory": PROPS})
        body = show("GET with propertiesWithHistory (query param)", resp, token)
        hist = (body or {}).get("propertiesWithHistory", {})
        jt = [h["value"] for h in hist.get("jobtitle", [])]
        ls = [h["value"] for h in hist.get("lifecyclestage", [])]
        results["history_has_old_jobtitle"] = "v1" in jt and "v2" in jt
        results["history_has_old_lifecyclestage"] = "lead" in ls and "marketingqualifiedlead" in ls
        results["history_has_timestamps"] = all("timestamp" in h for h in hist.get("jobtitle", []))

        # Batch read form (body field), as shown in the contacts guide.
        resp = c.post("/crm/v3/objects/contacts/batch/read", json={
            "propertiesWithHistory": ["jobtitle"], "inputs": [{"id": cid}]})
        body = show("batch read with propertiesWithHistory (body field)", resp, token)
        results["batch_read_supports_history"] = resp.status_code == 200 and bool(
            body["results"][0].get("propertiesWithHistory", {}).get("jobtitle"))

        # Rollback test: set back to the old values.
        resp = c.patch(f"/crm/v3/objects/contacts/{cid}", json={"properties": {"jobtitle": "v1"}})
        body = show("rollback jobtitle -> v1", resp, token)
        results["rollback_jobtitle"] = resp.status_code == 200 and body["properties"]["jobtitle"] == "v1"

        resp = c.patch(f"/crm/v3/objects/contacts/{cid}", json={"properties": {"lifecyclestage": "lead"}})
        body = show("rollback lifecyclestage MQL -> lead (direct)", resp, token)
        direct_ok = resp.status_code == 200 and body["properties"].get("lifecyclestage") == "lead"
        print(f"\nDirect backwards move worked: {direct_ok}")
        if not direct_ok:
            # Commonly described workaround: clear the value first, then set it. Verify, do not assume.
            resp = c.patch(f"/crm/v3/objects/contacts/{cid}", json={"properties": {"lifecyclestage": ""}})
            show("rollback step 1: clear lifecyclestage", resp, token)
            resp = c.patch(f"/crm/v3/objects/contacts/{cid}", json={"properties": {"lifecyclestage": "lead"}})
            body = show("rollback step 2: set lifecyclestage -> lead", resp, token)
            results["rollback_lifecyclestage_via_clear"] = (
                resp.status_code == 200 and body["properties"].get("lifecyclestage") == "lead")
        else:
            results["rollback_lifecyclestage_direct"] = True

        resp = c.get(f"/crm/v3/objects/contacts/{cid}", params={"propertiesWithHistory": PROPS})
        show("final history after rollback", resp, token)
    finally:
        archive_contacts(c, token, created)

print("\n=== SPIKE 2 SUMMARY")
for k, v in results.items():
    print(f"{k}: {'PASS' if v else 'FAIL'}")
