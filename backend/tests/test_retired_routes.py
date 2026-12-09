from fastapi.testclient import TestClient

from vendor_intelligence.api.main import app


def test_superseded_project_draft_and_scope_routes_are_not_exposed():
    client = TestClient(app)
    for path in (
        "/api/v1/projects",
        "/api/v1/assessments/00000000-0000-4000-8000-000000000001",
        "/api/v1/intake/validate",
    ):
        assert client.get(path).status_code == 404
        assert client.post(path, json={}).status_code == 404
    paths = client.get("/openapi.json").json()["paths"]
    assert not any(
        "projects" in path or "assessments" in path or "intake/validate" in path for path in paths
    )
    assert "/api/v1/chat/stream" in paths


def test_health_still_reports_liveness_only():
    assert TestClient(app).get("/healthz").json() == {
        "status": "ok",
        "service": "vendor-intelligence-api",
    }
