import hashlib
import hmac
import json
from typing import Any
from urllib.parse import quote

from pydantic import ValidationError

from sparkth.lib.cache import CacheService, get_cache_service
from sparkth.lib.enums import Auth, Method
from sparkth.lib.exceptions import AuthenticationError, LMSRequestError
from sparkth.lib.http import BaseHttpClient
from sparkth.lib.log import get_logger
from sparkth.lib.settings import get_settings
from sparkth.plugins.openedx.config import OpenEdxConfig
from sparkth.plugins.openedx.constants import (
    OPENEDX_ACCESS_TOKEN_CACHE_PREFIX,
    OPENEDX_ACCESS_TOKEN_TTL_MARGIN_SECONDS,
)
from sparkth.plugins.openedx.schemas import TokenResponse

logger = get_logger(__name__)


def get_xblock_endpoint(course_id: str, locator: str) -> str:
    """Return the Studio content-store path that reads, writes and deletes one XBlock."""
    return f"api/contentstore/v0/xblock/{course_id}/{quote(locator, safe='')}"


def access_token_cache(user_id: int, config: OpenEdxConfig) -> tuple[CacheService, str]:
    """Return the shared cache and the key of the Open edX access token for ``user_id`` and ``config``.

    The key carries an HMAC of the LMS URL, username and password, so saving new settings moves the
    user to a new key and the old token just expires. The HMAC uses the server secret, so the key
    reveals nothing about the settings.
    """
    settings = get_settings()
    cache = get_cache_service(settings.REDIS_URL, settings.REDIS_KEY_TTL)
    material = "\n".join((str(config.lms_url), config.lms_username, config.lms_password))
    digest = hmac.new(settings.SECRET_KEY.encode(), material.encode(), hashlib.sha256).hexdigest()
    return cache, cache.make_key(OPENEDX_ACCESS_TOKEN_CACHE_PREFIX, str(user_id), digest)


class OpenEdxApiClient(BaseHttpClient):
    """HTTP client for the Open edX LMS and Studio REST APIs, with an access token its subclass supplies.

    ``user_id`` is the Sparkth user the client acts for. A subclass says where Studio is, loads the
    token before the first request, and decides what a token Open edX rejects means.
    """

    def __init__(self, lms_url: str, user_id: int) -> None:
        super().__init__(lms_url, Auth.JWT)
        self.user_id = user_id
        self.access_token: str | None = None

    @property
    def studio_url(self) -> str:
        """The Studio base URL, without a trailing slash."""
        raise NotImplementedError

    @property
    def token(self) -> str | None:
        return self.access_token

    async def _load_token(self) -> None:
        """Set the access token the client's requests carry."""
        raise NotImplementedError

    async def _replace_rejected_token(self) -> None:
        """Set a new access token after Open edX rejected the current one, or raise when there is none to get."""
        raise NotImplementedError

    async def _request_dict(
        self,
        method: Method,
        endpoint: str,
        *,
        base_url: str | None = None,
        params: dict[str, Any] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Call ``_request`` with the user's token and assert the response is a JSON object.

        A 401 replaces the token and retries once; a second 401 propagates.
        """
        if self.access_token is None:
            await self._load_token()
        try:
            result = await self._request(method, endpoint, base_url=base_url, params=params, payload=payload)
        except LMSRequestError as e:
            if e.status_code != 401:
                raise
            logger.warning(f"Open edX rejected the token for {method} {endpoint} (user {self.user_id})")
            await self._replace_rejected_token()
            result = await self._request(method, endpoint, base_url=base_url, params=params, payload=payload)
        if not isinstance(result, dict):
            raise ValueError(f"Expected JSON object from {method} {endpoint}, got {type(result).__name__}")
        return result

    async def authenticate(self) -> dict[str, Any]:
        """Return the authenticated user's profile from the LMS user API."""
        return await self._request_dict(Method.GET, "api/user/v1/me")

    async def get(self, base_url: str, endpoint: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """Send a GET request to ``base_url/endpoint`` and return the response as a JSON object."""
        return await self._request_dict(Method.GET, endpoint, base_url=base_url, params=params)

    async def post(self, base_url: str, endpoint: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Send a POST request with a JSON body to ``base_url/endpoint`` and return the response as a JSON object."""
        return await self._request_dict(Method.POST, endpoint, base_url=base_url, payload=payload)

    async def put(self, base_url: str, endpoint: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Send a PUT request with a JSON body to ``base_url/endpoint`` and return the response as a JSON object."""
        return await self._request_dict(Method.PUT, endpoint, base_url=base_url, payload=payload)

    async def patch(self, base_url: str, endpoint: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Send a PATCH request with a JSON body to ``base_url/endpoint`` and return the response as a JSON object."""
        return await self._request_dict(Method.PATCH, endpoint, base_url=base_url, payload=payload)

    async def delete(self, base_url: str, endpoint: str) -> dict[str, Any]:
        """Send a DELETE request to ``base_url/endpoint`` and return the response as a JSON object."""
        return await self._request_dict(Method.DELETE, endpoint, base_url=base_url)


class OpenEdxClient(OpenEdxApiClient):
    """Open edX client built from the user's stored ``OpenEdxConfig``.

    It grants its own access token with the configured credentials on first use and caches it for
    ``user_id``, the Sparkth user the client acts for, and those settings, so the token is shared
    by that user's later calls and never reaches the model. A 401 drops the cached token and the
    request is retried once with a fresh one.
    """

    def __init__(self, config: OpenEdxConfig, user_id: int) -> None:
        super().__init__(str(config.lms_url), user_id)
        self.config = config
        self.client_id = "login-service-client-id"

    @property
    def studio_url(self) -> str:
        """The Studio base URL from the stored settings, without a trailing slash."""
        return str(self.config.studio_url).rstrip("/")

    async def get_token(self) -> TokenResponse:
        """Exchange the configured username/password for a JWT via the OAuth2 password grant."""
        auth_url = f"{self.base_url}/oauth2/access_token"
        form = {
            "client_id": self.client_id,
            "grant_type": "password",
            "token_type": "jwt",
            "username": self.config.lms_username,
            "password": self.config.lms_password,
        }

        async with self.session.post(auth_url, data=form) as resp:
            if resp.status >= 300:
                raise await self._handle_error_response(Method.POST, auth_url, resp)

            text = await resp.text()
            try:
                data = json.loads(text)
            except json.JSONDecodeError as e:
                raise LMSRequestError(
                    Method.POST, auth_url, resp.status, "Expected JSON from the token endpoint"
                ) from e

        try:
            token_response = TokenResponse.model_validate(data)
        except ValidationError as e:
            # Log only where each field failed; the error's input holds the token response.
            problems = [(".".join(map(str, err["loc"])), err["type"]) for err in e.errors()]
            logger.warning(f"Open edX token response from {auth_url} has an unexpected shape: {problems}")
            raise LMSRequestError(Method.POST, auth_url, 200, "Unexpected token response shape") from None

        if not token_response.access_token.strip():
            raise AuthenticationError(401, "empty access_token")

        return token_response

    async def _load_token(self) -> None:
        """Use the user's cached token, or grant one and cache it.

        The cache entry expires a margin before the token does, or after the cache default TTL
        when Open edX reports no expiry. The token is stored in Redis as plain text. That is
        acceptable because it is a short-lived access token and the cache entry expires with it,
        while the password itself is never cached.
        """
        cache, key = access_token_cache(self.user_id, self.config)
        cached = await cache.get(key)
        if cached:
            self.access_token = cached
            return

        granted = await self.get_token()
        ttl = None
        if granted.expires_in is not None:
            ttl = max(granted.expires_in - OPENEDX_ACCESS_TOKEN_TTL_MARGIN_SECONDS, 1)
        await cache.set(key, granted.access_token, ttl)
        self.access_token = granted.access_token

    async def _replace_rejected_token(self) -> None:
        """Drop the cached token Open edX rejected, then grant a new one and cache it."""
        cache, key = access_token_cache(self.user_id, self.config)
        await cache.delete(key)
        await self._load_token()
