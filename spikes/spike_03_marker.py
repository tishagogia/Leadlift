"""Spike 3: create a task + note on a contact with a marker [leadlift:<id>] in the body,
then find them with the search API. Measures search indexing delay.

Run:  python spikes/spike_03_marker.py
If HubSpot refuses for a missing scope, the 403 body is printed (it should name the scope).
"""

import time
from datetime import datetime, timezone

from _hubspot import archive_contacts, client, get_token, run_id, show

token = get_token()
rid = run_id()
marker_id = f"spike3{rid}"          # letters+digits only, in case search splits on punctuation
marker = f"[leadlift:{marker_id}]"
created_contacts: list[str] = []
created = {"tasks": [], "notes": []}
results: dict[str, object] = {}
now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")

# Default association type ids are UNVERIFIED (docs examples suggest task->contact 204,
# note->contact 202). We use them and check the association afterwards.
TASK_TO_CONTACT = 204
NOTE_TO_CONTACT = 202


def search(c, obj: str, body_prop: str, value: str, op: str) -> int:
    resp = c.post(f"/crm/v3/objects/{obj}/search", json={
        "filterGroups": [{"filters": [{"propertyName": body_prop, "operator": op, "value": value}]}],
        "properties": [body_prop],
        "limit": 10,
    })
    if resp.status_code != 200:
        show(f"search {obj} {op} {value!r}", resp, token)
        return -1
    return resp.json().get("total", 0)


with client(token) as c:
    try:
        resp = c.post("/crm/v3/objects/contacts", json={"properties": {
            "email": f"test+spike3-{rid}@example.com", "firstname": "Spike3", "lastname": "Synthetic"}})
        body = show("create contact", resp, token)
        cid = body["id"]
        created_contacts.append(cid)

        resp = c.post("/crm/v3/objects/tasks", json={
            "properties": {
                "hs_timestamp": now_iso,
                "hs_task_subject": f"Follow up {marker}",
                "hs_task_body": f"Synthetic follow-up task. {marker}",
                "hs_task_status": "NOT_STARTED",
                "hs_task_type": "TODO",
            },
            "associations": [{"to": {"id": cid}, "types": [
                {"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": TASK_TO_CONTACT}]}],
        })
        body = show("create task", resp, token)
        results["create_task_status"] = resp.status_code
        if resp.status_code == 201:
            created["tasks"].append(body["id"])

        resp = c.post("/crm/v3/objects/notes", json={
            "properties": {"hs_timestamp": now_iso, "hs_note_body": f"Synthetic note. {marker}"},
            "associations": [{"to": {"id": cid}, "types": [
                {"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": NOTE_TO_CONTACT}]}],
        })
        body = show("create note", resp, token)
        results["create_note_status"] = resp.status_code
        if resp.status_code == 201:
            created["notes"].append(body["id"])

        if created["tasks"] and created["notes"]:
            # Check the associations really point at the contact.
            for obj, oid in (("tasks", created["tasks"][0]), ("notes", created["notes"][0])):
                resp = c.get(f"/crm/v4/objects/{obj}/{oid}/associations/contacts")
                show(f"{obj} -> contacts associations", resp, token)

            # Poll search until both are found by the id part (CONTAINS_TOKEN), max 120 s.
            start = time.monotonic()
            found = {"tasks": None, "notes": None}
            while time.monotonic() - start < 120 and None in found.values():
                for obj, prop in (("tasks", "hs_task_body"), ("notes", "hs_note_body")):
                    if found[obj] is None and search(c, obj, prop, marker_id, "CONTAINS_TOKEN") > 0:
                        found[obj] = round(time.monotonic() - start, 1)
                if None in found.values():
                    time.sleep(5)
            results["seconds_until_task_searchable"] = found["tasks"]
            results["seconds_until_note_searchable"] = found["notes"]

            # Which marker spellings does search accept? (after indexing)
            for label, value in (
                ("id only", marker_id),
                ("full marker", marker),
                ("leadlift:id", f"leadlift:{marker_id}"),
                ("wildcard *id-prefix*", f"*{marker_id[:8]}*"),
                ("just 'leadlift'", "leadlift"),
            ):
                results[f"note search CONTAINS_TOKEN {label}"] = search(
                    c, "notes", "hs_note_body", value, "CONTAINS_TOKEN")
            # Plain full-text query form.
            resp = c.post("/crm/v3/objects/notes/search", json={"query": marker_id, "limit": 10})
            results["note search 'query' id only"] = resp.json().get("total") if resp.status_code == 200 else resp.status_code
    finally:
        for obj in ("tasks", "notes"):
            if created[obj]:
                resp = c.post(f"/crm/v3/objects/{obj}/batch/archive",
                              json={"inputs": [{"id": i} for i in created[obj]]})
                show(f"cleanup: archive {obj}", resp, token)
        archive_contacts(c, token, created_contacts)

print("\n=== SPIKE 3 SUMMARY (marker:", marker, ")")
for k, v in results.items():
    print(f"{k}: {v}")
