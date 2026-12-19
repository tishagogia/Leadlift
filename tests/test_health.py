from fastapi.testclient import TestClient

from leadlift.api.app import create_app


def test_health_ok():
    resp = TestClient(create_app()).get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_settings_hide_secrets(monkeypatch):
    from leadlift.core.config import Settings

    monkeypatch.setenv("HUBSPOT_TOKEN", "secret-token-value")
    s = Settings(_env_file=None)
    assert s.hubspot_token.get_secret_value() == "secret-token-value"
    assert "secret-token-value" not in repr(s)
