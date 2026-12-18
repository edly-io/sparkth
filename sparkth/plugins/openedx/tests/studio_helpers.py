"""Shared builders for the Studio tests: a signing key, a registered site, author tokens and an open session."""

import json
from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.encryption import get_encryption_service
from sparkth.lib.models import LLMConfig
from sparkth.lib.security import create_access_token
from sparkth.lib.settings import get_settings
from sparkth.plugins.openedx.models import OpenEdxSite
from sparkth.plugins.openedx.studio.access import CourseAccess
from sparkth.plugins.openedx.studio.cache import store_author_token, store_course_access
from sparkth.plugins.openedx.studio.session import STUDIO_SITE_CLAIM

SITE_ID = "edly-acme"
COURSE_KEY = "course-v1:Acme+BIO101+2027"
KEY_ID = "test-key"
ISSUER = "https://lms.acme.example/oauth2"
AUDIENCE = "openedx"
STUDIO_ORIGIN = "https://apps.acme.example"

CONVERSATIONS_URL = "/api/v1/compose/conversations"
GET_PROVIDER = "sparkth.plugins.compose.routes.utils.turn.get_provider"
COMPLETE_TURN = "sparkth.plugins.compose.routes.utils.turn.complete_turn"
# The author of the Studio tests: the account the suite seeds as user 1, linked to the site's user 42.
AUTHOR = "existing-user"
AUTHOR_ID = 1
AUTHOR_TOKEN = "author-jwt"
STUDIO = "https://studio.acme.example"
UNIT = "block-v1:Acme+BIO101+2027+type@vertical+block@unit1"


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


async def seed_key(session: AsyncSession, user_id: int, secret: str = "sk-author") -> int:
    """An active AI key held by ``user_id`` whose secret is ``secret``, committed, returning its id."""
    config = LLMConfig(
        user_id=user_id,
        name=f"key-{user_id}",
        provider="openai",
        model="gpt-4o",
        encrypted_key=get_encryption_service(get_settings().ENCRYPTION_KEY).encrypt(secret),
        masked_key="sk-***",
    )
    session.add(config)
    await session.commit()
    await session.refresh(config)
    assert config.id is not None
    return config.id


async def open_session(*, with_access: bool = True, **access_overrides: Any) -> dict[str, str]:
    """Cache what an open Studio session of the author holds, and return the headers of its requests."""
    await store_author_token(AUTHOR_TOKEN, AUTHOR_ID, SITE_ID, 3000)
    if with_access:
        access = CourseAccess.model_validate(get_access_body(**access_overrides))
        await store_course_access(access, AUTHOR_ID, SITE_ID)
    return get_headers(SITE_ID)


def get_headers(site_id: str | None) -> dict[str, str]:
    """The headers of a request by the author: of a Studio session of ``site_id``, or of a plain login."""
    claims = {"sub": AUTHOR, STUDIO_SITE_CLAIM: site_id} if site_id is not None else {"sub": AUTHOR}
    return {"Authorization": f"Bearer {create_access_token(claims)}"}


def get_context(**changes: Any) -> dict[str, Any]:
    return {"site_id": SITE_ID, "course_key": COURSE_KEY, "surface": "unit", "block_key": UNIT, **changes}


def get_turn_body(llm_config_id: int | None = None, **changes: Any) -> dict[str, Any]:
    body: dict[str, Any] = {"messages": [{"role": "user", "content": "Add a summary"}], **changes}
    if llm_config_id is not None:
        body["llm_config_id"] = llm_config_id
    return body


def get_turn_answer() -> dict[str, Any]:
    """What a finished turn returns, for a test that stands in for the model."""
    return {"content": "On it.", "metadata": {}, "routing": MagicMock(agent=None, refused=False)}


def get_studio_http(*responses: AsyncMock) -> MagicMock:
    """A session whose requests answer ``responses`` in order."""
    http = MagicMock()
    http.request.side_effect = list(responses)
    http.closed = False
    http.close = AsyncMock()
    return http
