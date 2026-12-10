import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import jwt
import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema, DropSchema

from vendor_intelligence.api import auth
from vendor_intelligence.api.auth import TokenVerifier
from vendor_intelligence.api.main import app
from vendor_intelligence.storage.checkpoints import library_table_filter
from vendor_intelligence.storage.database import Base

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
    engine = create_engine(
        url,
        connect_args={
            "connect_timeout": 5,
            "options": f"-c search_path={schema}",
        },
    )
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
    monkeypatch.setattr(
        auth,
        "get_verifier",
        lambda: TokenVerifier(
            issuer,
            "authenticated",
            lambda _: public,
        ),
    )

    def headers(subject):
        now = datetime.now(UTC)
        token = jwt.encode(
            {
                "sub": str(subject),
                "iss": issuer,
                "aud": "authenticated",
                "iat": now,
                "exp": now + timedelta(minutes=5),
                "role": "authenticated",
            },
            private,
            algorithm="RS256",
        )
        return {"Authorization": f"Bearer {token}"}

    previous = app.dependency_overrides.copy()
    try:
        with TestClient(app, headers=headers(OWNER), raise_server_exceptions=False) as client:
            yield client, headers(OTHER)
    finally:
        app.dependency_overrides = previous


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
        rows = connection.execute(
            text("""
            SELECT c.relname, c.relrowsecurity
            FROM pg_class c JOIN pg_namespace n ON c.relnamespace = n.oid
            WHERE n.nspname = current_schema()
              AND c.relname IN ('projects', 'assessment_drafts', 'audit_events')
        """)
        ).all()
        browser_grants = connection.execute(
            text("""
            SELECT privilege_type FROM information_schema.table_privileges
            WHERE table_schema = current_schema()
              AND table_name IN ('projects', 'assessment_drafts', 'audit_events')
              AND grantee IN ('PUBLIC', 'anon', 'authenticated')
        """)
        ).all()
    assert len(rows) == 3
    assert all(row.relrowsecurity for row in rows)
    assert browser_grants == []


def test_cleanup_metadata_preserves_retired_tables_without_schema_changes(database):
    with database.connect() as connection:
        context = MigrationContext.configure(
            connection, opts={"include_object": library_table_filter}
        )
        assert compare_metadata(context, Base.metadata) == []


def test_existing_project_data_remains_after_chat_activity(database):
    from vendor_intelligence.domain.chat_contracts import ChatRequest
    from vendor_intelligence.storage.chat_store import ChatStore
    from vendor_intelligence.storage.legacy_models import Project

    with Session(database) as session, session.begin():
        project = Project(owner_id=OWNER, name="Existing personal project")
        session.add(project)
        session.flush()
        project_id = project.id
    store = ChatStore(database)
    turn = store.prepare(OWNER, ChatRequest(request_id=uuid4(), message="Current chat input"), {})
    store.finish(OWNER, turn.run_id, "completed", "Current chat reply", {}, 1, None)
    with Session(database) as session:
        assert session.get(Project, project_id).name == "Existing personal project"
