from app.core.config import settings


async def test_health_reports_database_and_queue(client):
    response = await client.get("/api/v1/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "healthy"
    assert body["database"] == "connected"
    assert body["valkey"] == "connected"


async def test_health_reports_the_deployment_mode_and_commit(client, monkeypatch):
    """NFR-23: what the release smoke check verifies before it signs in."""
    commit = "0123456789abcdef0123456789abcdef01234567"
    monkeypatch.setattr(settings, "ENVIRONMENT", "staging")
    monkeypatch.setattr(settings, "BUILD_COMMIT", commit)

    body = (await client.get("/api/v1/health")).json()

    assert body["environment"] == "staging"
    assert body["commit"] == commit


async def test_health_reports_an_unknown_commit_when_none_was_set(client, monkeypatch):
    monkeypatch.setattr(settings, "BUILD_COMMIT", "")

    body = (await client.get("/api/v1/health")).json()

    assert body["environment"] == "development"
    assert body["commit"] == "unknown"


async def test_health_exposes_nothing_but_status_fields(client):
    """Public endpoint: the mode and commit are the only additions."""
    body = (await client.get("/api/v1/health")).json()

    assert set(body) == {"status", "database", "valkey", "environment", "commit"}
