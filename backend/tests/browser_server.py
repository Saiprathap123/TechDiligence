"""Local-only browser fixture: synthetic OAuth, real JWT checks/API/PostgreSQL.

Never imported by production. Requires a disposable TEST_DATABASE_URL.
"""

import asyncio
import base64
import hashlib
import os
import secrets
import sys
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode
from uuid import uuid4

import jwt
import uvicorn
from alembic import command
from alembic.config import Config
from chat_fakes import SyntheticResearchModel, SyntheticSources, summary
from chat_fakes import response as model_response
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import create_engine
from sqlalchemy.schema import CreateSchema, DropSchema

from vendor_intelligence.api import auth
from vendor_intelligence.api import chat as chat_api
from vendor_intelligence.api.auth import TokenVerifier
from vendor_intelligence.api.main import app
from vendor_intelligence.domain.intake import UnderstandingDecision
from vendor_intelligence.storage.database import get_engine

ISSUER = "https://synthetic-auth.example/auth/v1"
ORIGIN = os.environ.get("BROWSER_TEST_ORIGIN", "http://127.0.0.1:3000")
PRIVATE = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PUBLIC = jwt.PyJWK.from_json(jwt.algorithms.RSAAlgorithm.to_jwk(PRIVATE.public_key()))
codes: dict[str, tuple[str, str]] = {}
pending: dict[str, str] = {}
refresh: dict[str, str] = {}
refresh_counts: dict[str, int] = {}


@asynccontextmanager
async def lifespan(_app):
    url = os.environ["TEST_DATABASE_URL"]
    admin = create_engine(url, connect_args={"connect_timeout": 5})
    schema = "test_browser_" + uuid4().hex
    with admin.begin() as connection:
        connection.execute(CreateSchema(schema))
    engine = create_engine(url, connect_args={"options": f"-c search_path={schema}"})
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    original_engine = chat_api.get_engine
    try:
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
        auth.get_verifier = lambda: TokenVerifier(ISSUER, "authenticated", lambda _: PUBLIC)
        app.dependency_overrides[get_engine] = lambda: engine
        chat_api.get_engine = lambda: engine
        app.dependency_overrides[chat_api.get_provider] = lambda: SyntheticChatProvider()
        app.dependency_overrides[chat_api.get_sources] = lambda: SyntheticSources()
        yield
    finally:
        app.dependency_overrides.clear()
        chat_api.get_engine = original_engine
        engine.dispose()
        with admin.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))
        admin.dispose()


app.router.lifespan_context = lifespan


class SyntheticChatProvider(SyntheticResearchModel):
    """Only the test server imports this provider; production has no mock toggle."""

    model = "synthetic-model"

    async def generate(self, task, data, schema):
        if task == "verify" and any(
            "fixture verification quota" in item["text"] for item in data["requirements"]
        ):
            import httpx
            from groq import RateLimitError

            raise RateLimitError(
                "private fixture diagnostic",
                body=None,
                response=httpx.Response(429, request=httpx.Request("POST", "https://api.groq.com")),
            )
        return await super().generate(task, data, schema)

    async def understand(self, messages, state):
        if "fixture provider failure" in messages[-1].content:
            raise ValueError("sensitive test diagnostic")
        await asyncio.sleep(30 if "fixture slow response" in messages[-1].content else 1.5)
        if messages[-1].content.startswith("fixture summarize"):
            return summary(messages), {"input_tokens": 12, "output_tokens": 7}
        if messages[-1].content.startswith("fixture confirm"):
            return UnderstandingDecision(intent="confirm", brief=None, reply=""), {
                "input_tokens": 12,
                "output_tokens": 7,
            }
        return model_response("What deployment do you prefer?"), {
            "input_tokens": 12,
            "output_tokens": 7,
        }


def user(subject):
    return {
        "id": subject,
        "aud": "authenticated",
        "role": "authenticated",
        "email": f"{subject[:8]}@example.test",
        "app_metadata": {},
        "user_metadata": {},
        "created_at": "2026-01-01T00:00:00Z",
    }


def session(subject, expires_in=3600):
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "sub": subject,
            "iss": ISSUER,
            "aud": "authenticated",
            "role": "authenticated",
            "iat": now,
            "exp": now + timedelta(seconds=expires_in),
        },
        PRIVATE,
        algorithm="RS256",
    )
    refresh_token = secrets.token_urlsafe(32)
    refresh[refresh_token] = subject
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": expires_in,
        "refresh_token": refresh_token,
        "user": user(subject),
    }


@app.get("/auth/v1/authorize")
def authorize(redirect_to: str, code_challenge: str, provider: str):
    if redirect_to != ORIGIN + "/auth/callback" or provider != "github":
        raise HTTPException(400)
    key = secrets.token_urlsafe(16)
    pending[key] = code_challenge
    return HTMLResponse(
        f'<h1>Synthetic sign-in fixture</h1><a href="/fixture/approve/{key}/1">Demo owner</a>'
        f'<a href="/fixture/approve/{key}/2">Other owner</a>'
        f'<a href="/fixture/approve/{key}/3">Expiring owner</a>'
    )


@app.get("/fixture/approve/{key}/{account}")
def approve(key: str, account: int):
    challenge = pending.pop(key, None)
    if not challenge or account not in (1, 2, 3):
        raise HTTPException(400)
    code = secrets.token_urlsafe(24)
    codes[code] = (challenge, f"{account:08d}-0000-4000-8000-000000000001")
    return RedirectResponse(ORIGIN + "/auth/callback?" + urlencode({"code": code}), status_code=303)


@app.post("/auth/v1/token")
async def token(request: Request, grant_type: str):
    data = await request.json()
    if grant_type == "pkce":
        issued = codes.pop(data.get("auth_code"), None)
        verifier = data.get("code_verifier", "")
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .decode()
            .rstrip("=")
        )
        if not issued or not verifier or not secrets.compare_digest(issued[0], challenge):
            raise HTTPException(400, "Invalid code or verifier")
        return session(issued[1], 30 if issued[1].startswith("00000003") else 3600)
    if grant_type == "refresh_token":
        subject = refresh.pop(data.get("refresh_token"), None)
        if subject:
            refresh_counts[subject] = refresh_counts.get(subject, 0) + 1
            return session(subject)
    raise HTTPException(400)


@app.get("/fixture/refresh-count")
def refresh_count():
    return {"count": sum(refresh_counts.values())}


@app.get("/auth/v1/user")
def current_user(request: Request):
    try:
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        claims = jwt.decode(
            token,
            PRIVATE.public_key(),
            algorithms=["RS256"],
            audience="authenticated",
            issuer=ISSUER,
        )
        return user(claims["sub"])
    except jwt.PyJWTError:
        raise HTTPException(401) from None


@app.post("/auth/v1/logout")
def logout(request: Request):
    try:
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        claims = jwt.decode(
            token,
            PRIVATE.public_key(),
            algorithms=["RS256"],
            audience="authenticated",
            issuer=ISSUER,
        )
        for key in [key for key, subject in refresh.items() if subject == claims["sub"]]:
            del refresh[key]
    except jwt.PyJWTError:
        raise HTTPException(401) from None
    return Response(status_code=204)


if __name__ == "__main__":
    loop = "vendor_intelligence.api.loop:new_loop" if sys.platform == "win32" else "auto"
    uvicorn.run(app, host="127.0.0.1", port=8001, access_log=False, loop=loop)
