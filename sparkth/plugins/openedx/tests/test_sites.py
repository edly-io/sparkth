"""Tests for the Open edX site registry and the command that registers a site."""

import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy.exc import OperationalError
from sqlmodel.ext.asyncio.session import AsyncSession
from typer.testing import CliRunner

from sparkth.lib.cors import OriginSourceUnavailable
from sparkth.plugins.openedx.cli import app as openedx_cli
from sparkth.plugins.openedx.cli import get_site_registration, register_site
from sparkth.plugins.openedx.config import get_openedx_settings
from sparkth.plugins.openedx.exceptions import InvalidOpenEdxSite, OpenEdxSiteNotFound
from sparkth.plugins.openedx.models import OpenEdxSite
from sparkth.plugins.openedx.sites import get_enabled_site, get_studio_origins
from sparkth.plugins.openedx.tests.studio_helpers import SITE_ID, generate_signing_key, get_jwks, get_site


@pytest.fixture(scope="module")
def signing_key() -> rsa.RSAPrivateKey:
    return generate_signing_key()


def get_site_file(tmp_path: Path, signing_key: rsa.RSAPrivateKey, **overrides: Any) -> Path:
    """Write a site description to a JSON file and return its path."""
    details: dict[str, Any] = {
        "id": SITE_ID,
        "name": "Acme",
        "lms_url": "https://lms.acme.example/",
        "studio_url": "https://studio.acme.example",
        "jwt_issuer": "https://lms.acme.example/oauth2",
        "jwt_audience": "openedx",
        "jwks": get_jwks(signing_key),
        "allowed_origins": ["https://Apps.Acme.example/"],
    }
    details.update(overrides)
    path = tmp_path / "site.json"
    path.write_text(json.dumps(details))
    return path


async def test_registering_a_site_saves_it_enabled(
    session: AsyncSession, tmp_path: Path, signing_key: rsa.RSAPrivateKey
) -> None:
    site, created = await register_site(get_site_registration(get_site_file(tmp_path, signing_key)))

    assert created is True
    saved = await session.get(OpenEdxSite, SITE_ID)
    assert saved is not None
    assert saved.enabled is True
    assert saved.lms_url == "https://lms.acme.example"
    assert saved.allowed_origins == ["https://apps.acme.example"]
    assert saved.jwks == get_jwks(signing_key)
    assert site.id == SITE_ID


async def test_registering_the_same_id_again_replaces_the_site(
    session: AsyncSession, tmp_path: Path, signing_key: rsa.RSAPrivateKey
) -> None:
    await register_site(get_site_registration(get_site_file(tmp_path, signing_key)))
    changed = get_site_file(tmp_path, signing_key, name="Acme Academy", enabled=False, allowed_origins=[])

    _, created = await register_site(get_site_registration(changed))

    assert created is False
    saved = await session.get(OpenEdxSite, SITE_ID)
    assert saved is not None
    await session.refresh(saved)
    assert (saved.name, saved.enabled, saved.allowed_origins) == ("Acme Academy", False, [])


@pytest.mark.parametrize(
    "overrides",
    [
        {"id": "Edly Acme"},
        {"jwks": {"keys": []}},
        {"jwks": {"keys": [{"kty": "oct", "k": "c2VjcmV0LXNlY3JldC1zZWNyZXQtc2VjcmV0"}]}},
        {"jwks": {"keys": [{"kty": "RSA", "n": "AQAB", "e": "AQAB", "d": "AQAB"}]}},
        {"jwks": {"keys": [{"kty": "RSA", "e": "AQAB"}]}},
        {"allowed_origins": ["https://apps.acme.example/authoring"]},
        {"allowed_origins": ["apps.acme.example"]},
        {"studio_url": "not-a-url"},
        {"surprise": True},
    ],
    ids=[
        "id-not-a-slug",
        "no-keys",
        "symmetric-key",
        "private-key",
        "broken-key",
        "origin-with-path",
        "origin-without-scheme",
        "bad-url",
        "unknown-field",
    ],
)
def test_details_that_cannot_be_used_are_refused(
    tmp_path: Path, signing_key: rsa.RSAPrivateKey, overrides: dict[str, Any]
) -> None:
    with pytest.raises(InvalidOpenEdxSite):
        get_site_registration(get_site_file(tmp_path, signing_key, **overrides))


def test_a_file_that_is_not_json_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "site.json"
    path.write_text("{not json")

    with pytest.raises(InvalidOpenEdxSite):
        get_site_registration(path)


def test_the_command_reports_bad_details_and_exits_non_zero(tmp_path: Path, signing_key: rsa.RSAPrivateKey) -> None:
    path = get_site_file(tmp_path, signing_key, jwks={"keys": []})

    result = CliRunner().invoke(openedx_cli, ["register-site", str(path)])

    assert result.exit_code == 1
    assert "jwks" in result.output


def test_the_command_registers_the_site_it_is_given(tmp_path: Path, signing_key: rsa.RSAPrivateKey) -> None:
    result = CliRunner().invoke(openedx_cli, ["register-site", str(get_site_file(tmp_path, signing_key))])

    assert result.exit_code == 0
    assert f"Registered Open edX site '{SITE_ID}'" in result.output


async def test_only_an_enabled_site_can_be_looked_up_for_a_session(
    session: AsyncSession, signing_key: rsa.RSAPrivateKey
) -> None:
    session.add(get_site(signing_key))
    session.add(get_site(signing_key, id="edly-off", enabled=False))
    await session.commit()

    assert (await get_enabled_site(SITE_ID, session)).id == SITE_ID
    with pytest.raises(OpenEdxSiteNotFound):
        await get_enabled_site("edly-off", session)
    with pytest.raises(OpenEdxSiteNotFound):
        await get_enabled_site("nowhere", session)


async def test_studio_origins_come_from_enabled_sites_only(
    session: AsyncSession, signing_key: rsa.RSAPrivateKey, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_openedx_settings(), "studio_sessions_enabled", True)
    session.add(get_site(signing_key, allowed_origins=["https://apps.acme.example", "https://studio.acme.example"]))
    session.add(get_site(signing_key, id="edly-off", enabled=False, allowed_origins=["https://off.example"]))
    await session.commit()

    assert await get_studio_origins() == {"https://apps.acme.example", "https://studio.acme.example"}


async def test_no_origin_is_trusted_while_studio_sessions_are_switched_off(
    session: AsyncSession, signing_key: rsa.RSAPrivateKey, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_openedx_settings(), "studio_sessions_enabled", False)
    session.add(get_site(signing_key))
    await session.commit()

    assert await get_studio_origins() == set()


async def test_origins_that_cannot_be_read_are_reported_as_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_openedx_settings(), "studio_sessions_enabled", True)

    with (
        patch("sparkth.plugins.openedx.sites.session_scope", side_effect=OperationalError("SELECT", {}, Exception())),
        pytest.raises(OriginSourceUnavailable),
    ):
        await get_studio_origins()


@pytest.mark.parametrize("failure", [ConnectionRefusedError(), TimeoutError()], ids=["refused", "timed-out"])
async def test_a_database_that_cannot_be_reached_is_reported_as_unavailable(
    monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    monkeypatch.setattr(get_openedx_settings(), "studio_sessions_enabled", True)

    with (
        patch("sparkth.plugins.openedx.sites.session_scope", side_effect=failure),
        pytest.raises(OriginSourceUnavailable),
    ):
        await get_studio_origins()
