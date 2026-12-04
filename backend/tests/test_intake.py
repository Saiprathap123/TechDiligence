from fastapi.testclient import TestClient

from vendor_intelligence.api import app

client = TestClient(app)


def intake() -> dict:
    return {
        "title": "Database decision",
        "entry_point": "comparison",
        "candidates": ["Candidate A", "Candidate B"],
        "requirements": [
            {"id": "self-host", "statement": "Must support self-hosting", "hard_constraint": True},
            {"id": "sdk", "statement": "Must have a Python SDK", "hard_constraint": False},
        ],
    }


def test_validation_preserves_each_requirement_and_candidate_pair() -> None:
    response = client.post("/api/v1/intake/validate", json=intake())
    assert response.status_code == 200
    result = response.json()
    assert result["requirement_ids"] == ["self-host", "sdk"]
    assert result["candidate_count"] == 2
    assert result["required_finding_count"] == 4
    assert result["status"] == "validated"
    assert result["research_started"] is False
    assert result["cash_spend_allowed_usd"] == 0


def test_duplicate_requirement_ids_are_rejected_instead_of_losing_requirements() -> None:
    payload = intake()
    payload["requirements"][1]["id"] = "self-host"
    assert client.post("/api/v1/intake/validate", json=payload).status_code == 422


def test_case_insensitive_duplicate_candidates_are_rejected() -> None:
    payload = intake()
    payload["candidates"] = ["Candidate A", " candidate a "]
    assert client.post("/api/v1/intake/validate", json=payload).status_code == 422


def test_unknown_fields_cannot_enable_spending() -> None:
    payload = intake()
    payload["allow_paid_calls"] = True
    assert client.post("/api/v1/intake/validate", json=payload).status_code == 422


def test_empty_requirements_and_out_of_range_candidate_counts_are_rejected() -> None:
    for changes in [
        {"requirements": []},
        {"candidates": ["Only one"]},
        {"candidates": [f"Candidate {n}" for n in range(6)]},
        {"title": "   "},
    ]:
        assert client.post("/api/v1/intake/validate", json=intake() | changes).status_code == 422


def test_health_does_not_claim_database_or_model_readiness() -> None:
    result = client.get("/healthz").json()
    assert result == {"status": "ok", "service": "vendor-intelligence-api"}
