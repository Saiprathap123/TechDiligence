import os
from collections.abc import Callable
from functools import cache
from typing import Annotated
from urllib.parse import urlsplit
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt.exceptions import PyJWKClientConnectionError

bearer = HTTPBearer(auto_error=False)


class TokenVerifier:
    def __init__(self, issuer: str, audience: str, resolve_key: Callable[[str], jwt.PyJWK]) -> None:
        self.issuer = issuer
        self.audience = audience
        self.resolve_key = resolve_key

    def verify(self, token: str) -> UUID:
        if len(token) > 8192 or jwt.get_unverified_header(token).get("alg") not in {
            "RS256",
            "ES256",
        }:
            raise jwt.InvalidTokenError("Unsupported token")
        claims = jwt.decode(
            token,
            self.resolve_key(token),
            algorithms=["RS256", "ES256"],
            issuer=self.issuer,
            audience=self.audience,
            options={"require": ["exp", "iat", "sub", "iss", "aud"], "strict_aud": True},
        )
        if claims.get("role") != "authenticated":
            raise jwt.InvalidTokenError("User token required")
        return UUID(claims["sub"])


@cache
def get_verifier() -> TokenVerifier:
    issuer = os.environ.get("AUTH_ISSUER", "").rstrip("/")
    audience = os.environ.get("AUTH_AUDIENCE", "authenticated")
    parsed = urlsplit(issuer)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.query
        or parsed.fragment
        or parsed.username
        or parsed.password
        or not audience
    ):
        raise HTTPException(status_code=503, detail="Authentication is not configured")
    client = jwt.PyJWKClient(f"{issuer}/.well-known/jwks.json", timeout=5, lifespan=300)
    return TokenVerifier(issuer, audience, client.get_signing_key_from_jwt)


def current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> UUID:
    unauthorized = HTTPException(
        status_code=401,
        detail="Invalid or missing access token",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None:
        raise unauthorized
    try:
        return get_verifier().verify(credentials.credentials)
    except PyJWKClientConnectionError:
        raise HTTPException(status_code=503, detail="Authentication is unavailable") from None
    except (jwt.PyJWTError, ValueError, TypeError):
        raise unauthorized from None
