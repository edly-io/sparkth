"""Shared builders for the Studio session tests: a signing key, a registered site and author tokens."""

import json
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from sparkth.plugins.openedx.models import OpenEdxSite

SITE_ID = "edly-acme"
COURSE_KEY = "course-v1:Acme+BIO101+2027"
KEY_ID = "test-key"
ISSUER = "https://lms.acme.example/oauth2"
AUDIENCE = "openedx"
STUDIO_ORIGIN = "https://apps.acme.example"


def generate_signing_key() -> rsa.RSAPrivateKey:
    """Return a fresh RSA key, small enough to generate quickly and large enough for RS512."""
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def get_jwks(key: rsa.RSAPrivateKey, key_id: str = KEY_ID) -> dict[str, Any]:
    """Return the public JWK set for ``key``, shaped like a site's ``JWT_PUBLIC_SIGNING_JWK_SET``."""
    jwk = json.loads(RSAAlgorithm.to_jwk(key.public_key()))
    jwk["kid"] = key_id
    return {"keys": [jwk]}


def get_site(key: rsa.RSAPrivateKey, **overrides: Any) -> OpenEdxSite:
    """Return an unsaved, enabled site that trusts ``key``."""
    fields: dict[str, Any] = {
        "id": SITE_ID,
        "name": "Acme",
        "lms_url": "https://lms.acme.example",
        "studio_url": "https://studio.acme.example",
        "jwt_issuer": ISSUER,
        "jwt_audience": AUDIENCE,
        "jwks": get_jwks(key),
        "allowed_origins": [STUDIO_ORIGIN],
        "enabled": True,
    }
    fields.update(overrides)
    return OpenEdxSite(**fields)


def sign_author_token(
    key: rsa.RSAPrivateKey,
    *,
    algorithm: str = "RS512",
    key_id: str | None = KEY_ID,
    lifetime: timedelta = timedelta(hours=1),
    **claim_overrides: Any,
) -> str:
    """Return a JWT shaped like the one Studio mints for an author; a claim set to ``None`` is left out."""
    claims: dict[str, Any] = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "exp": datetime.now(timezone.utc) + lifetime,
        "user_id": 42,
        "preferred_username": "author1",
        "email": "author1@example.com",
        "email_verified": True,
    }
    claims.update(claim_overrides)
    claims = {name: value for name, value in claims.items() if value is not None}
    headers = {"kid": key_id} if key_id else None
    return jwt.encode(claims, key, algorithm=algorithm, headers=headers)


def get_access_body(**overrides: Any) -> dict[str, Any]:
    """Return Studio's answer to a course access check, for an author who may write."""
    body: dict[str, Any] = {
        "lms_user_id": 42,
        "username": "author1",
        "email": "author1@example.com",
        "name": "Author One",
        "course_key": COURSE_KEY,
        "role": "instructor",
        "can_write": True,
        "enabled": True,
    }
    body.update(overrides)
    return body
