"""One contract, two CRMs. The SAME tests run against SimCRM (always) and HubSpotAdapter
(only when LEADLIFT_LIVE_HUBSPOT=1 and HUBSPOT_TOKEN is set; uses the test account, synthetic
contacts, everything archived at the end).

If both pass, SimCRM is a faithful stand-in for HubSpot for the behaviour we rely on.
"""

from __future__ import annotations

import os
import time
import uuid
from datetime import UTC, datetime

import pytest

from leadlift.core.config import get_settings
from leadlift.crm import NoteInput, NotFound, TaskInput
from leadlift.crm.hubspot import HubSpotAdapter
from leadlift.crm.sim import SimCRM

LIVE = os.environ.get("LEADLIFT_LIVE_HUBSPOT") == "1"


class Tracker:
    """Wraps an adapter and archives everything it created when the test ends."""

    def __init__(self, crm):
        self.crm, self.created = crm, []

    def __getattr__(self, name):
        return getattr(self.crm, name)

    def contact(self, **props):
        email = f"test+contract-{uuid.uuid4().hex[:10]}@example.com"
        res = self.crm.upsert_contact(email, {"lastname": "Synthetic", **props})
        self.created.append(("contacts", res.id))
        return email, res

    def track(self, created):
        self.created.append((created.object_type, created.id))
        return created


@pytest.fixture(params=["sim", pytest.param("hubspot", marks=pytest.mark.live)])
def crm(request):
    if request.param == "sim":
        yield Tracker(SimCRM(search_lag_s=0))  # the lag itself is tested in test_executor
        return
    token = get_settings().hubspot_token.get_secret_value()
    if not (LIVE and token):
        pytest.skip("live HubSpot contract tests need LEADLIFT_LIVE_HUBSPOT=1 and HUBSPOT_TOKEN")
    adapter = HubSpotAdapter(token)
    t = Tracker(adapter)
    yield t
    for object_type, record_id in reversed(t.created):
        try:
            adapter.archive_object(object_type, record_id)
        except NotFound:
            pass
    adapter.close()


def _marker():
    return f"[leadlift:{uuid.uuid4()}]"


def test_upsert_creates_then_updates_same_contact(crm):
    email, first = crm.contact(firstname="Ada")
    assert first.created is True
    second = crm.upsert_contact(email, {"firstname": "Ada2"})
    assert second.created is False and second.id == first.id
    rec = crm.get_record("contacts", first.id, ["firstname", "email"])
    assert rec.properties == {"firstname": "Ada2", "email": email}


def test_new_contact_gets_lifecycle_lead(crm):
    _, res = crm.contact()
    rec = crm.get_record("contacts", res.id, ["lifecyclestage"])
    assert rec.properties["lifecyclestage"] == "lead"


def test_update_then_history_has_old_value_newest_first(crm):
    _, res = crm.contact(jobtitle="before")
    crm.update_properties("contacts", res.id, {"jobtitle": "after"})
    hist = crm.read_history("contacts", res.id, ["jobtitle"])["jobtitle"]
    assert [h.value for h in hist[:2]] == ["after", "before"]
    assert hist[0].timestamp >= hist[1].timestamp


def test_lifecycle_backwards_is_silent_noop_and_clear_then_set_works(crm):
    _, res = crm.contact()
    crm.update_properties("contacts", res.id, {"lifecyclestage": "marketingqualifiedlead"})
    crm.update_properties("contacts", res.id, {"lifecyclestage": "lead"})  # no error...
    rec = crm.get_record("contacts", res.id, ["lifecyclestage"])
    assert rec.properties["lifecyclestage"] == "marketingqualifiedlead"  # ...but no change
    crm.update_properties("contacts", res.id, {"lifecyclestage": ""})
    crm.update_properties("contacts", res.id, {"lifecyclestage": "lead"})
    rec = crm.get_record("contacts", res.id, ["lifecyclestage"])
    assert rec.properties["lifecyclestage"] == "lead"


def test_task_and_note_carry_marker_and_can_be_read_by_id(crm):
    _, contact = crm.contact()
    marker = _marker()
    now = datetime.now(UTC)
    task = crm.track(
        crm.create_task(
            TaskInput(
                contact_id=contact.id,
                subject="Follow up",
                body="Call them",
                marker=marker,
                timestamp=now,
            )
        )
    )
    note = crm.track(
        crm.create_note(NoteInput(contact_id=contact.id, body="Note", marker=marker, timestamp=now))
    )
    t = crm.get_record("tasks", task.id, ["hs_task_body", "hs_task_subject"])
    n = crm.get_record("notes", note.id, ["hs_note_body"])
    assert marker in t.properties["hs_task_body"]
    assert t.properties["hs_task_subject"] == "Follow up"
    assert marker in n.properties["hs_note_body"]


def test_archived_object_is_not_found(crm):
    _, res = crm.contact()
    crm.archive_object("contacts", res.id)
    with pytest.raises(NotFound):
        crm.get_record("contacts", res.id, ["email"])


def test_unknown_id_is_not_found(crm):
    with pytest.raises(NotFound):
        crm.get_record("contacts", "999999999999", ["email"])


def test_marker_search_eventually_finds_task(crm):
    """Search lags (~7 s on HubSpot, Spike 3), so poll for up to 60 s."""
    _, contact = crm.contact()
    marker = _marker()
    task = crm.track(
        crm.create_task(
            TaskInput(
                contact_id=contact.id,
                subject="Find me",
                body="Searchable",
                marker=marker,
                timestamp=datetime.now(UTC),
            )
        )
    )
    deadline = time.monotonic() + 60
    found: list[str] = []
    while time.monotonic() < deadline:
        found = crm.find_by_marker("tasks", marker)
        if found:
            break
        time.sleep(3)
    assert found == [task.id]
    assert crm.find_by_marker("tasks", _marker()) == []  # a different marker finds nothing
