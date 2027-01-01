"""Studio requests that create, change and read XBlocks."""

import hashlib
import json
import urllib
from dataclasses import dataclass
from typing import Any

from sparkth.lib.enums import Method
from sparkth.lib.exceptions import AuthenticationError, LMSRequestError
from sparkth.plugins.openedx.client import OpenEdxClient
from sparkth.plugins.openedx.studio.assets import get_portable_data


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
    nullout: list[str] | None = None,
) -> dict[str, Any]:
    """Send a content change, a publish directive, fields to clear, or any of them for one XBlock to Studio.

    ``publish`` is Open edX's own directive on this endpoint: ``make_public`` releases the block
    and everything under it to learners. It is the one change that carries no ``data`` or
    ``metadata``, which is why the guard below accepts a body holding nothing else.

    ``nullout`` names the fields Studio sets to None. A None inside ``metadata`` deletes the field instead,
    which reverts it to the block's default.
    """
    endpoint = _xblock_endpoint(course_id, locator)

    if data is None and metadata is None and publish is None and nullout is None:
        raise LMSRequestError(Method.PATCH, endpoint, 400, "Nothing to update: provide `data` and/or `metadata`")

    body: dict[str, Any] = {}
    if data is not None:
        body["data"] = data
    if metadata is not None:
        body["metadata"] = metadata
    if publish is not None:
        body["publish"] = publish
    if nullout is not None:
        body["nullout"] = nullout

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


@dataclass(frozen=True)
class BlockDraft:
    """The draft of one XBlock as Studio returns it.

    Attributes:
        locator: The block's usage key, such as ``block-v1:Org+N+R+type@html+block@intro``.
        data: The block's content, or ``None`` when Studio returns none.
        metadata: The fields the author has set on the block, such as ``display_name``.
    """

    locator: str
    data: str | None
    metadata: dict[str, Any]


async def get_block_draft(client: OpenEdxClient, course_id: str, locator: str) -> BlockDraft:
    """Read one XBlock's draft from Studio.

    Studio returns the content with the course's file URLs in a course-specific, versioned form, not the
    ``/static/`` form the content was written with. A block whose content is not text, such as drag and
    drop, cannot be read: Studio fails on it.

    Args:
        client: The client that sends the request to Studio.
        course_id: The course the block belongs to, such as ``course-v1:Org+N+R``.
        locator: The block's usage key.

    Returns:
        The block's content and metadata.

    Raises:
        LMSRequestError: When Studio refuses the read, fails on the block (500), cannot be reached, or
            returns content or metadata of a kind a block draft cannot hold.
    """
    endpoint = _xblock_endpoint(course_id, locator)
    try:
        reply = await client.get(client.studio_url, endpoint)
    except LMSRequestError as err:
        if err.status_code != 500:
            raise
        raise LMSRequestError(
            Method.GET,
            endpoint,
            500,
            f"Studio could not read the draft of {locator}; a block whose content is not text cannot be read",
        ) from err
    data = reply.get("data")
    metadata = reply.get("metadata")
    if data is not None and not isinstance(data, str):
        raise LMSRequestError(Method.GET, endpoint, 502, f"Studio returned the content of {locator} as non-text")
    if metadata is not None and not isinstance(metadata, dict):
        raise LMSRequestError(Method.GET, endpoint, 502, f"Studio returned the metadata of {locator} as non-object")
    return BlockDraft(locator, data, metadata or {})


def get_fingerprint(draft: BlockDraft, course_id: str) -> str:
    """Get a digest of a draft's content and metadata, which changes whenever the author's work does.

    The same content and metadata always give the same digest, whatever the order of the metadata's keys.
    The course's file URLs are taken in their ``/static/`` form first, so a digest, a delivery host or a
    lock that Studio adds when it renders them never changes the result.

    Args:
        draft: The draft to digest.
        course_id: The course the block belongs to, such as ``course-v1:Org+N+R``.

    Returns:
        The digest, as hexadecimal text.
    """
    data = None if draft.data is None else get_portable_data(draft.data, course_id)
    body = json.dumps({"data": data, "metadata": draft.metadata}, sort_keys=True)
    return hashlib.sha256(body.encode()).hexdigest()
