import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import jwt
import pytest
from alembic import command
from alembic.config import Config
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, inspect, select, text
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema, DropSchema

from vendor_intelligence import auth
from vendor_intelligence.api import app
from vendor_intelligence.auth import TokenVerifier
from vendor_intelligence.database import get_engine
from vendor_intelligence.models import AssessmentDraft, AuditEvent, Project

pytestmark = pytest.mark.postgres
OWNER = uuid4()
OTHER = uuid4()


def migrate(engine, revision="head", downgrade=False):
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        (command.downgrade if downgrade else command.upgrade)(config, revision)


@pytest.fixture
def database():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.fail("TEST_DATABASE_URL is required; use a disposable PostgreSQL test database")
    admin = create_engine(url, connect_args={"connect_timeout": 5})
    schema = "test_techdiligence_" + uuid4().hex
    with admin.begin() as connection:
        connection.execute(CreateSchema(schema))
    engine = create_engine(url, connect_args={
        "connect_timeout": 5, "options": f"-c search_path={schema}",
    })
    try:
        migrate(engine)
        yield engine
    finally:
        engine.dispose()
        with admin.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))
        admin.dispose()


@pytest.fixture
def clients(database, monkeypatch):
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = jwt.PyJWK.from_json(jwt.algorithms.RSAAlgorithm.to_jwk(private.public_key()))
    issuer = "https://example.supabase.co/auth/v1"
    monkeypatch.setattr(auth, "get_verifier", lambda: TokenVerifier(
        issuer, "authenticated", lambda _: public,
    ))

    def headers(subject):
        now = datetime.now(UTC)
        token = jwt.encode({
            "sub": str(subject), "iss": issuer, "aud": "authenticated",
            "iat": now, "exp": now + timedelta(minutes=5), "role": "authenticated",
        }, private, algorithm="RS256")
        return {"Authorization": f"Bearer {token}"}

    previous = app.dependency_overrides.copy()
    app.dependency_overrides[get_engine] = lambda: database
    try:
        with TestClient(app, headers=headers(OWNER), raise_server_exceptions=False) as client:
            yield client, headers(OTHER)
    finally:
        app.dependency_overrides = previous


def intake():
    return {
        "title": "Data platform", "entry_point": "existing_stack",
        "candidates": ["Current deployment", "Alternative deployment"],
        "requirements": [
            {"id": "self-host", "statement": "Self-hosted deployment", "hard_constraint": True},
            {"id": "sdk", "statement": "Python SDK", "hard_constraint": False},
        ],
    }


def create_project(client):
    response = client.post("/api/v1/projects", json={"name": "Demo application"})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_draft_and_audit_survive_a_new_database_session(clients, database):
    client, _ = clients
    project_id = create_project(client)
    response = client.post(f"/api/v1/projects/{project_id}/assessments", json=intake())
    assert response.status_code == 201, response.text
    saved = response.json()
    assert saved["status"] == "draft"
    assert saved["revision"] == 1
    assert saved["intake"] == intake()
    assert client.get(f"/api/v1/assessments/{saved['id']}").json() == saved
    with Session(database) as session:
        draft = session.scalar(select(AssessmentDraft))
        assert draft.intake["requirements"] == intake()["requirements"]
        audit = session.scalars(select(AuditEvent).order_by(AuditEvent.created_at)).all()
        assert [item.event_type for item in audit] == ["project.created", "assessment.created"]
        assert all(item.actor_id == OWNER for item in audit)


def test_foreign_owner_cannot_read_list_or_write_a_project(clients):
    client, other_headers = clients
    project_id = create_project(client)
    path = f"/api/v1/projects/{project_id}/assessments"
    draft = client.post(path, json=intake()).json()
    assert client.get("/api/v1/projects", headers=other_headers).json()["items"] == []
    assert client.get(path, headers=other_headers).status_code == 404
    assert client.post(path, json=intake(), headers=other_headers).status_code == 404
    foreign = client.get(f"/api/v1/assessments/{draft['id']}", headers=other_headers)
    missing = client.get(f"/api/v1/assessments/{uuid4()}", headers=other_headers)
    assert foreign.status_code == missing.status_code == 404
    assert foreign.json() == missing.json()


def test_invalid_draft_and_owner_spoofing_leave_no_rows(clients, database):
    client, _ = clients
    assert client.post("/api/v1/projects", json={
        "name": "Spoofed", "owner_id": str(OTHER),
    }).status_code == 422
    project_id = create_project(client)
    payload = intake()
    payload["requirements"][1]["id"] = "self-host"
    response = client.post(f"/api/v1/projects/{project_id}/assessments", json=payload)
    assert response.status_code == 422
    with Session(database) as session:
        assert session.scalar(select(func.count()).select_from(AssessmentDraft)) == 0
        assert session.scalar(select(func.count()).select_from(AuditEvent)) == 1


def test_failed_audit_insert_rolls_back_the_real_project_write(clients, database):
    client, _ = clients

    def break_audit(mapper, connection, target):
        target.event_type = "not-an-allowed-event"

    event.listen(AuditEvent, "before_insert", break_audit)
    try:
        response = client.post("/api/v1/projects", json={"name": "Must roll back"})
        assert response.status_code == 503
        assert response.json() == {"detail": "Persistence is unavailable"}
    finally:
        event.remove(AuditEvent, "before_insert", break_audit)
    with Session(database) as session:
        assert session.scalar(select(func.count()).select_from(Project)) == 0
        assert session.scalar(select(func.count()).select_from(AuditEvent)) == 0


def test_failed_assessment_audit_keeps_the_project_but_rolls_back_the_draft(clients, database):
    client, _ = clients
    project_id = create_project(client)

    def break_assessment_audit(mapper, connection, target):
        if target.event_type == "assessment.created":
            target.event_type = "not-an-allowed-event"

    event.listen(AuditEvent, "before_insert", break_assessment_audit)
    try:
        response = client.post(f"/api/v1/projects/{project_id}/assessments", json=intake())
        assert response.status_code == 503
    finally:
        event.remove(AuditEvent, "before_insert", break_assessment_audit)
    with Session(database) as session:
        assert session.scalar(select(func.count()).select_from(Project)) == 1
        assert session.scalar(select(func.count()).select_from(AssessmentDraft)) == 0
        assert session.scalar(select(func.count()).select_from(AuditEvent)) == 1


def test_assessment_lists_only_include_the_selected_owned_project(clients):
    client, _ = clients
    first_project = create_project(client)
    second_project = create_project(client)
    first_path = f"/api/v1/projects/{first_project}/assessments"
    second_path = f"/api/v1/projects/{second_project}/assessments"
    own_ids = {client.post(first_path, json=intake()).json()["id"] for _ in range(2)}
    foreign_id = client.post(second_path, json=intake()).json()["id"]
    page = client.get(first_path + "?limit=1&offset=1").json()
    assert len(page["items"]) == 1
    assert page["items"][0]["id"] in own_ids
    assert page["items"][0]["id"] != foreign_id


def test_missing_database_configuration_fails_closed(clients, monkeypatch):
    client, _ = clients
    app.dependency_overrides.pop(get_engine)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    get_engine.cache_clear()
    response = client.get("/api/v1/projects")
    assert response.status_code == 503
    assert response.json() == {"detail": "Persistence is unavailable"}


def test_lists_are_paginated_and_limits_are_bounded(clients):
    client, _ = clients
    for _ in range(3):
        create_project(client)
    first = client.get("/api/v1/projects?limit=1&offset=0").json()
    second = client.get("/api/v1/projects?limit=1&offset=1").json()
    assert len(first["items"]) == len(second["items"]) == 1
    assert first["items"][0]["id"] != second["items"][0]["id"]
    assert client.get("/api/v1/projects?limit=101").status_code == 422
    assert client.get("/api/v1/projects?offset=-1").status_code == 422


def test_migration_round_trip_is_limited_to_the_fixture_schema(database):
    migrate(database, "base", downgrade=True)
    assert not {"projects", "assessment_drafts", "audit_events"} & set(
        inspect(database).get_table_names()
    )
    migrate(database)
    assert {"projects", "assessment_drafts", "audit_events"} <= set(
        inspect(database).get_table_names()
    )


def test_app_tables_are_closed_to_direct_browser_access(database):
    with database.connect() as connection:
        rows = connection.execute(text("""
            SELECT c.relname, c.relrowsecurity
            FROM pg_class c JOIN pg_namespace n ON c.relnamespace = n.oid
            WHERE n.nspname = current_schema()
              AND c.relname IN ('projects', 'assessment_drafts', 'audit_events')
        """)).all()
        browser_grants = connection.execute(text("""
            SELECT privilege_type FROM information_schema.table_privileges
            WHERE table_schema = current_schema()
              AND table_name IN ('projects', 'assessment_drafts', 'audit_events')
              AND grantee IN ('PUBLIC', 'anon', 'authenticated')
        """)).all()
    assert len(rows) == 3
    assert all(row.relrowsecurity for row in rows)
    assert browser_grants == []
