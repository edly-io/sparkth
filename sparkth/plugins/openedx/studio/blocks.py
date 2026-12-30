"""Studio requests that create and change XBlocks."""

import urllib
from typing import Any

from sparkth.lib.enums import Method
from sparkth.lib.exceptions import AuthenticationError, LMSRequestError
from sparkth.plugins.openedx.client import OpenEdxClient


async def create_basic_component(
    client: OpenEdxClient,
    course_id: str,
    unit_locator: str,
    kind: str,
    display_name: str,
) -> str:
    create_url = f"api/contentstore/v0/xblock/{course_id}"

    payload = {
        "category": kind,
        "parent_locator": unit_locator,
        "display_name": display_name,
    }

    try:
        created = await client.post(client.studio_url, create_url, payload)
    except AuthenticationError as e:
        raise LMSRequestError(Method.POST, create_url, e.status_code, e.message) from e

    if isinstance(created, dict):
        locator = created.get("locator") or created.get("usage_key") or created.get("id")
        if isinstance(locator, str):
            return locator

    if isinstance(created, list) and created:
        first = created[0]
        locator = first.get("locator") or first.get("usage_key") or first.get("id")
        if isinstance(locator, str):
            return locator

    raise LMSRequestError(Method.POST, create_url, 500, "Invalid response format: missing locator")


def _xblock_endpoint(course_id: str, locator: str) -> str:
    """Return the content-store path that reads and writes one XBlock."""
    return f"api/contentstore/v0/xblock/{course_id}/{urllib.parse.quote(locator, safe='')}"


async def update_xblock_content(
    client: OpenEdxClient,
    course_id: str,
    locator: str,
    data: str | None,
    metadata: dict[str, Any] | None,
    publish: str | None = None,
) -> dict[str, Any]:
    """Send a content change, a publish directive, or both for one XBlock to Studio.

    ``publish`` is Open edX's own directive on this endpoint: ``make_public`` releases the block
    and everything under it to learners. It is the one change that carries no ``data`` or
    ``metadata``, which is why the guard below accepts a body holding nothing else.
    """
    endpoint = _xblock_endpoint(course_id, locator)

    if data is None and metadata is None and publish is None:
        raise LMSRequestError(Method.PATCH, endpoint, 400, "Nothing to update: provide `data` and/or `metadata`")

    body: dict[str, Any] = {}
    if data is not None:
        body["data"] = data
    if metadata is not None:
        body["metadata"] = metadata
    if publish is not None:
        body["publish"] = publish

    try:
        response = await client.patch(client.studio_url, endpoint, body)
    except AuthenticationError as err:
        raise LMSRequestError(
            Method.PATCH,
            endpoint,
            err.status_code,
            f"Updating XBlock {locator} for course ({course_id}) failed: {err.message}",
        ) from err

    return response
