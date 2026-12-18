"""The registry of Open edX sites that may open Studio sessions.

This module was generated with LLM (Claude) assistance.
"""

from typing import Any
from urllib.parse import urlsplit

import jwt
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.cors import OriginSourceUnavailable
from sparkth.lib.db import session_scope
from sparkth.lib.i18n import _
from sparkth.plugins.compose.lib.studio import SITE_ID_PATTERN
from sparkth.plugins.openedx.config import get_openedx_settings
from sparkth.plugins.openedx.exceptions import OpenEdxSiteNotFound
from sparkth.plugins.openedx.models import OpenEdxSite


class SiteRegistration(BaseModel):
    """The details an operator gives to register an Open edX site.

    Attributes:
        id: The slug the site's Studio sends as its site id.
        name: The site's display name.
        lms_url: The site's LMS base URL.
        studio_url: The site's Studio base URL.
        jwt_issuer: The issuer the site's author tokens carry.
        jwt_audience: The audience the site's author tokens carry.
        jwks: The site's public signing key set, with at least one key.
        allowed_origins: The browser origins Studio is served from, each a scheme and host with no path.
        llm_config_id: The AI key that pays for the site's Studio use, once it exists.
        service_user_id: The account that owns that key, once it exists.
        enabled: Whether the site may open Studio sessions.
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=SITE_ID_PATTERN, max_length=64)
    name: str = Field(min_length=1, max_length=255)
    lms_url: HttpUrl
    studio_url: HttpUrl
    jwt_issuer: str = Field(min_length=1, max_length=255)
    jwt_audience: str = Field(min_length=1, max_length=255)
    jwks: dict[str, Any]
    allowed_origins: list[str] = Field(default_factory=list)
    llm_config_id: int | None = None
    service_user_id: int | None = None
    enabled: bool = True

    @field_validator("jwks")
    @classmethod
    def validate_key_set(cls, value: dict[str, Any]) -> dict[str, Any]:
        """Accept only a set of RSA public keys, the only kind an author token can be checked with.

        A private key must never be stored, and any other key type would fail every token later.
        """
        keys = value.get("keys")
        if not isinstance(keys, list) or not keys:
            raise ValueError("jwks must be a JWK set with at least one key under 'keys'")
        if any(not isinstance(key, dict) or key.get("kty") != "RSA" or "d" in key for key in keys):
            raise ValueError("jwks must hold RSA public keys only")
        try:
            usable = jwt.PyJWKSet.from_dict(value).keys
        except jwt.PyJWKSetError:
            raise ValueError("jwks holds no key that can verify a signature") from None
        if len(usable) != len(keys):
            raise ValueError("jwks holds a key that cannot verify a signature")
        return value

    @field_validator("allowed_origins")
    @classmethod
    def validate_origins(cls, value: list[str]) -> list[str]:
        """Keep each origin in the exact form a browser sends: scheme and host, no path, lower case."""
        origins = []
        for origin in value:
            parts = urlsplit(origin)
            if parts.scheme not in ("http", "https") or not parts.netloc or parts.path.strip("/") or parts.query:
                raise ValueError(f"'{origin}' is not an origin such as https://apps.example.com")
            origins.append(f"{parts.scheme}://{parts.netloc}".lower())
        return origins


def _get_site_fields(registration: SiteRegistration) -> dict[str, Any]:
    """Return the registration as column values, with URLs as strings without a trailing slash."""
    fields = registration.model_dump()
    fields["lms_url"] = str(registration.lms_url).rstrip("/")
    fields["studio_url"] = str(registration.studio_url).rstrip("/")
    return fields


async def get_site_or_none(site_id: str, session: AsyncSession) -> OpenEdxSite | None:
    """Return the site with this id, enabled or not, or ``None`` when none is registered."""
    return await session.get(OpenEdxSite, site_id)


async def get_enabled_site(site_id: str, session: AsyncSession) -> OpenEdxSite:
    """Return the enabled site with this id.

    Raises:
        OpenEdxSiteNotFound: no site has the id, or the site is disabled.
    """
    site = await get_site_or_none(site_id, session)
    if site is None or not site.enabled:
        raise OpenEdxSiteNotFound(_("Unknown Open edX site"))
    return site


async def create_site(registration: SiteRegistration, session: AsyncSession) -> OpenEdxSite:
    """Add a site from ``registration`` and flush it. The caller commits."""
    site = OpenEdxSite(**_get_site_fields(registration))
    session.add(site)
    await session.flush()
    return site


async def update_site(site: OpenEdxSite, registration: SiteRegistration, session: AsyncSession) -> OpenEdxSite:
    """Replace every detail of ``site`` with ``registration`` and flush it. The caller commits."""
    for name, value in _get_site_fields(registration).items():
        setattr(site, name, value)
    site.update_timestamp()
    session.add(site)
    await session.flush()
    return site


async def get_studio_origins() -> set[str]:
    """Return the browser origins of every enabled site, read in a session of its own.

    No origin is trusted, and the database is not read, while Studio sessions are switched off.

    Raises:
        OriginSourceUnavailable: the sites cannot be read from the database.
    """
    if not get_openedx_settings().studio_sessions_enabled:
        return set()
    try:
        async with session_scope() as session:
            result = await session.exec(select(OpenEdxSite.allowed_origins).where(col(OpenEdxSite.enabled).is_(True)))
            return {origin for origins in result.all() for origin in origins}
    # A database that refuses the connection raises OSError before SQLAlchemy wraps anything.
    except (SQLAlchemyError, OSError, TimeoutError) as e:
        raise OriginSourceUnavailable(f"Could not read the Open edX sites: {type(e).__name__}") from e
