"""Tests for cross-origin access: only origins a plugin trusts get CORS headers."""

from collections.abc import Generator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from sparkth.core import cors
from sparkth.core.cors import (
    CORS_ORIGIN_SOURCES,
    AllowedOriginsCORSMiddleware,
    OriginSourceUnavailable,
    get_allowed_origins,
    invalidate_allowed_origins,
)
from sparkth.lib.plugins import SparkthPlugin

TRUSTED = "https://apps.acme.example"


class _OriginPlugin(SparkthPlugin):
    """A plugin whose trusted origins a test sets directly."""

    def __init__(self, name: str = "origin-test") -> None:
        super().__init__(name)
        self.origins: set[str] = {TRUSTED}
        self.calls = 0
        self.failing = False

    async def get_origins(self) -> set[str]:
        self.calls += 1
        if self.failing:
            raise OriginSourceUnavailable("database is down")
        return set(self.origins)


@pytest.fixture
def plugin() -> Generator[_OriginPlugin]:
    """Make one test plugin the only origin source, and restore the real sources afterwards."""
    registered = dict(CORS_ORIGIN_SOURCES._items)
    CORS_ORIGIN_SOURCES._items.clear()
    source_plugin = _OriginPlugin()
    CORS_ORIGIN_SOURCES.add_item(source_plugin, source_plugin.get_origins)
    invalidate_allowed_origins()
    yield source_plugin
    CORS_ORIGIN_SOURCES._items.clear()
    CORS_ORIGIN_SOURCES._items.update(registered)
    invalidate_allowed_origins()


async def _echo() -> dict[str, bool]:
    return {"ok": True}


@pytest.fixture
def api() -> AsyncClient:
    """A client for a one-route app behind the middleware."""
    application = FastAPI()
    application.add_api_route("/echo", _echo, methods=["POST"])
    application.add_middleware(AllowedOriginsCORSMiddleware)
    return AsyncClient(transport=ASGITransport(app=application), base_url="http://test")


PREFLIGHT = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "authorization,content-type"}


async def test_a_trusted_origin_gets_its_preflight_answered(plugin: _OriginPlugin, api: AsyncClient) -> None:
    response = await api.options("/echo", headers={"Origin": TRUSTED, **PREFLIGHT})

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == TRUSTED
    assert set(response.headers["access-control-allow-methods"].split(", ")) == {"GET", "POST", "PATCH", "DELETE"}
    allowed_headers = response.headers["access-control-allow-headers"].lower()
    assert "authorization" in allowed_headers and "content-type" in allowed_headers
    assert "access-control-allow-credentials" not in response.headers


async def test_a_trusted_origin_can_read_the_response(plugin: _OriginPlugin, api: AsyncClient) -> None:
    response = await api.post("/echo", headers={"Origin": TRUSTED})

    assert response.json() == {"ok": True}
    assert response.headers["access-control-allow-origin"] == TRUSTED
    assert "Origin" in response.headers["vary"]


async def test_another_origin_gets_no_cors_headers(plugin: _OriginPlugin, api: AsyncClient) -> None:
    response = await api.post("/echo", headers={"Origin": "https://evil.example"})

    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers


async def test_another_origin_has_its_preflight_left_to_the_app(plugin: _OriginPlugin, api: AsyncClient) -> None:
    response = await api.options("/echo", headers={"Origin": "https://evil.example", **PREFLIGHT})

    # The app's own answer to OPTIONS on a POST route: a route that handles its own
    # cross-origin callers still sees their preflights.
    assert response.status_code == 405
    assert "access-control-allow-origin" not in response.headers


async def test_a_request_without_an_origin_never_asks_the_sources(plugin: _OriginPlugin, api: AsyncClient) -> None:
    response = await api.post("/echo")

    assert response.status_code == 200
    assert plugin.calls == 0


async def test_with_no_trusted_origin_the_middleware_stays_out_of_the_way(
    plugin: _OriginPlugin, api: AsyncClient
) -> None:
    plugin.origins = set()

    response = await api.options("/echo", headers={"Origin": TRUSTED, **PREFLIGHT})

    assert response.status_code == 405


async def test_the_origins_are_reused_until_they_are_invalidated(plugin: _OriginPlugin, api: AsyncClient) -> None:
    await api.post("/echo", headers={"Origin": TRUSTED})
    plugin.origins = {"https://new.example"}
    stale = await api.post("/echo", headers={"Origin": "https://new.example"})

    invalidate_allowed_origins()
    fresh = await api.post("/echo", headers={"Origin": "https://new.example"})

    assert "access-control-allow-origin" not in stale.headers
    assert fresh.headers["access-control-allow-origin"] == "https://new.example"
    assert plugin.calls == 2


async def test_the_origins_are_asked_for_again_once_they_expire(
    plugin: _OriginPlugin, monkeypatch: pytest.MonkeyPatch
) -> None:
    await get_allowed_origins()
    monkeypatch.setattr(cors, "ALLOWED_ORIGINS_TTL_SECONDS", 0)

    await get_allowed_origins()

    assert plugin.calls == 2


async def test_a_source_that_cannot_be_read_trusts_no_origin_and_is_asked_again(plugin: _OriginPlugin) -> None:
    plugin.failing = True
    assert await get_allowed_origins() == frozenset()

    plugin.failing = False

    assert await get_allowed_origins() == frozenset({TRUSTED})
