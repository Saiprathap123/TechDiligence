from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from vendor_intelligence.api import auth
from vendor_intelligence.api.auth import TokenVerifier, current_user

ISSUER = "https://example.supabase.co/auth/v1"
SUBJECT = uuid4()


@pytest.fixture(scope="module")
def keys():
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = jwt.PyJWK.from_json(jwt.algorithms.RSAAlgorithm.to_jwk(private.public_key()))
    return private, jwk


def claims():
    now = datetime.now(UTC)
    return {
        "sub": str(SUBJECT), "iss": ISSUER, "aud": "authenticated",
        "iat": now, "exp": now + timedelta(minutes=5), "role": "authenticated",
    }


def test_signed_user_token_resolves_only_its_subject(keys):
    private, public = keys
    verifier = TokenVerifier(ISSUER, "authenticated", lambda _: public)
    token = jwt.encode(claims(), private, algorithm="RS256")
    assert verifier.verify(token) == SUBJECT


def test_elliptic_curve_user_tokens_are_supported():
    private = ec.generate_private_key(ec.SECP256R1())
    public = jwt.PyJWK.from_json(jwt.algorithms.ECAlgorithm.to_jwk(private.public_key()))
    token = jwt.encode(claims(), private, algorithm="ES256")
    assert TokenVerifier(ISSUER, "authenticated", lambda _: public).verify(token) == SUBJECT


@pytest.mark.parametrize("changes", [
    {"iss": "https://another.supabase.co/auth/v1"},
    {"aud": "another-api"},
    {"exp": datetime.now(UTC) - timedelta(minutes=1)},
    {"sub": "not-a-user-id"},
    {"role": "service_role"},
    {"exp": None},
])
def test_bad_claims_are_rejected(keys, changes):
    private, public = keys
    verifier = TokenVerifier(ISSUER, "authenticated", lambda _: public)
    token = jwt.encode(claims() | changes, private, algorithm="RS256")
    with pytest.raises((jwt.PyJWTError, ValueError, TypeError)):
        verifier.verify(token)


def test_wrong_signature_is_rejected(keys):
    _, public = keys
    other_private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    token = jwt.encode(claims(), other_private, algorithm="RS256")
    with pytest.raises(jwt.PyJWTError):
        TokenVerifier(ISSUER, "authenticated", lambda _: public).verify(token)


def test_hmac_cannot_be_substituted_for_asymmetric_auth(keys):
    _, public = keys
    token = jwt.encode(claims(), "test-only-synthetic-signing-secret-32-bytes", algorithm="HS256")
    with pytest.raises(jwt.PyJWTError):
        TokenVerifier(ISSUER, "authenticated", lambda _: public).verify(token)


def test_missing_bearer_token_is_unauthorized_without_database_access():
    app = FastAPI()

    @app.get("/protected")
    def protected(subject: Annotated[object, Depends(current_user)]):
        return {"subject": str(subject)}

    response = TestClient(app).get("/protected")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_missing_issuer_configuration_fails_closed(monkeypatch):
    monkeypatch.delenv("AUTH_ISSUER", raising=False)
    auth.get_verifier.cache_clear()
    app = FastAPI()

    @app.get("/protected")
    def protected(subject: Annotated[object, Depends(current_user)]):
        return {"subject": str(subject)}

    response = TestClient(app).get("/protected", headers={"Authorization": "Bearer synthetic"})
    assert response.status_code == 503
    assert response.json() == {"detail": "Authentication is not configured"}


def test_a_client_user_id_header_cannot_authorize_persistent_routes():
    from vendor_intelligence.api.main import app

    response = TestClient(app).get(
        "/api/v1/chat/conversations", headers={"X-User-ID": str(SUBJECT)},
    )
    assert response.status_code == 401
