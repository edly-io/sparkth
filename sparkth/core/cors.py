"""Cross-origin access for browser apps served from another origin than Sparkth.

This module was generated with LLM (Claude) assistance.

Sparkth's own frontend is same-origin and needs none of this. A plugin whose browser client
lives on another origin contributes the origins it trusts, and the middleware answers
cross-origin requests from those origins and no others.
"""

import time
from collections.abc import Awaitable, Callable

from starlette.datastructures import Headers
from starlette.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

from sparkth.lib.hooks import PluginHook
from sparkth.lib.log import get_logger

logger = get_logger(__name__)


class OriginSourceUnavailable(Exception):
    """Raised by an origin source that cannot say right now which origins it trusts."""


# Returns the browser origins a plugin trusts right now, or raises OriginSourceUnavailable.
OriginSource = Callable[[], Awaitable[set[str]]]

# Each item is the origin source a plugin contributes.
CORS_ORIGIN_SOURCES: PluginHook[OriginSource] = PluginHook()

# Seconds the collected origins are reused before the sources are asked again.
ALLOWED_ORIGINS_TTL_SECONDS = 60

# What a cross-origin client may send. Tokens travel in the Authorization header, never in cookies.
ALLOWED_METHODS = ["GET", "POST", "PATCH", "DELETE"]
ALLOWED_HEADERS = ["Authorization", "Content-Type"]

# The collected origins and the monotonic time they were collected at.
_cached_origins: frozenset[str] | None = None
_cached_at: float = 0.0


def invalidate_allowed_origins() -> None:
    """Forget the collected origins, so the next cross-origin request asks every source again.

    Call it after changing what a source returns. It reaches this process only: other workers
    pick the change up when their own copy expires.
    """
    global _cached_origins
    _cached_origins = None


async def get_allowed_origins() -> frozenset[str]:
    """Return every origin the registered sources trust, reusing the answer for a short while.

    A source that raises OriginSourceUnavailable is logged and contributes none, and that answer
    is not reused, so the next request asks again.
    """
    global _cached_origins, _cached_at
    if _cached_origins is not None and time.monotonic() - _cached_at < ALLOWED_ORIGINS_TTL_SECONDS:
        return _cached_origins

    origins: set[str] = set()
    complete = True
    for plugin, source in CORS_ORIGIN_SOURCES.iter_items():
        try:
            origins |= await source()
        except OriginSourceUnavailable as e:
            logger.error(f"Could not read the cross-origin allowlist of plugin '{plugin.name}': {e}")
            complete = False

    collected = frozenset(origins)
    if complete:
        _cached_origins = collected
        _cached_at = time.monotonic()
    return collected


class AllowedOriginsCORSMiddleware:
    """Answers cross-origin requests from the origins plugins trust, and leaves every other request alone.

    A request with no ``Origin`` header, or from an origin no plugin trusts, passes straight
    through, so a route that answers cross-origin callers itself keeps doing so. A request from
    a trusted origin is handled under a CORS policy for the trusted origins: credentials off,
    and only the methods and headers a token-bearing client needs.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._origins: frozenset[str] = frozenset()
        self._cors: CORSMiddleware | None = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        origin = Headers(scope=scope).get("origin") if scope["type"] == "http" else None
        if origin is None:
            await self.app(scope, receive, send)
            return

        origins = await get_allowed_origins()
        if origin not in origins:
            await self.app(scope, receive, send)
            return

        if self._cors is None or origins != self._origins:
            self._origins = origins
            self._cors = CORSMiddleware(
                self.app,
                allow_origins=sorted(origins),
                allow_methods=ALLOWED_METHODS,
                allow_headers=ALLOWED_HEADERS,
                allow_credentials=False,
            )
        await self._cors(scope, receive, send)
