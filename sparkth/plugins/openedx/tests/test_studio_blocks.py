"""Studio requests that read a block's draft and the fingerprint of what they read."""

import hashlib
import json
import urllib.parse
from typing import Any
from unittest.mock import patch

import pytest

from sparkth.lib.exceptions import LMSRequestError
from sparkth.lib.testing import FakeRedis
from sparkth.plugins.openedx.client import OpenEdxClient
from sparkth.plugins.openedx.studio.blocks import BlockDraft, get_block_draft, get_fingerprint
from sparkth.plugins.openedx.tests.conftest import OPENEDX_CONFIG, http_response, http_session

STUDIO_URL = str(OPENEDX_CONFIG.studio_url).rstrip("/")
COURSE_ID = "course-v1:Org+N+R"
LOCATOR = "block-v1:Org+N+R+type@html+block@intro"
TOKEN = '{"access_token": "tok-1"}'


async def read(session: Any) -> BlockDraft:
    """Read the draft of ``LOCATOR`` through a client that talks to ``session``."""
    with patch("sparkth.lib.http.ClientSession", return_value=session):
        async with OpenEdxClient(OPENEDX_CONFIG, 1) as client:
            return await get_block_draft(client, COURSE_ID, LOCATOR)


async def test_a_blocks_draft_is_read_with_its_data_and_metadata(fake_redis: FakeRedis) -> None:
    reply = {"id": LOCATOR, "data": "<p>Hi</p>", "metadata": {"display_name": "Intro"}, "category": "html"}
    session = http_session(TOKEN, http_response(200, json.dumps(reply)))

    draft = await read(session)

    assert draft == BlockDraft(LOCATOR, "<p>Hi</p>", {"display_name": "Intro"})
    get = session.request.call_args
    assert get.args[0] == "GET"
    assert (
        get.args[1]
        == f"{STUDIO_URL}/api/contentstore/v0/xblock/{COURSE_ID}/block-v1%3AOrg%2BN%2BR%2Btype%40html%2Bblock%40intro"
    )
    assert get.kwargs["headers"]["Accept"] == "application/json"


@pytest.mark.parametrize(
    ("reply", "data", "metadata"),
    [
        ({"id": LOCATOR}, None, {}),
        ({"id": LOCATOR, "data": None, "metadata": None}, None, {}),
        ({"id": LOCATOR, "data": ""}, "", {}),
    ],
)
async def test_a_block_without_data_or_metadata_has_none_in_their_place(
    fake_redis: FakeRedis, reply: dict[str, Any], data: str | None, metadata: dict[str, Any]
) -> None:
    session = http_session(TOKEN, http_response(200, json.dumps(reply)))

    draft = await read(session)

    assert (draft.data, draft.metadata) == (data, metadata)


@pytest.mark.parametrize(
    "reply",
    [{"id": LOCATOR, "data": {"zones": []}}, {"id": LOCATOR, "data": 7}, {"id": LOCATOR, "metadata": ["a"]}],
)
async def test_a_reply_with_data_or_metadata_of_the_wrong_kind_is_refused(
    fake_redis: FakeRedis, reply: dict[str, Any]
) -> None:
    session = http_session(TOKEN, http_response(200, json.dumps(reply)))

    with pytest.raises(LMSRequestError) as exc:
        await read(session)

    assert urllib.parse.quote(LOCATOR, safe="") in exc.value.url


async def test_a_block_studio_does_not_have_is_reported(fake_redis: FakeRedis) -> None:
    session = http_session(TOKEN, http_response(404, json.dumps({"message": "Not found"})))

    with pytest.raises(LMSRequestError) as exc:
        await read(session)

    assert exc.value.status_code == 404


def test_the_fingerprint_is_the_digest_of_the_data_and_metadata() -> None:
    draft = BlockDraft(LOCATOR, "<p>Hi</p>", {"b": 1, "a": {"y": 2, "x": 3}})
    body = json.dumps({"data": "<p>Hi</p>", "metadata": {"a": {"x": 3, "y": 2}, "b": 1}}, sort_keys=True)

    assert get_fingerprint(draft) == hashlib.sha256(body.encode()).hexdigest()


def test_the_fingerprint_ignores_metadata_key_order() -> None:
    first = BlockDraft(LOCATOR, "x", {"a": 1, "b": {"c": 1, "d": 2}})
    second = BlockDraft(LOCATOR, "x", {"b": {"d": 2, "c": 1}, "a": 1})

    assert get_fingerprint(first) == get_fingerprint(second)


def test_the_fingerprint_changes_when_the_data_changes() -> None:
    assert get_fingerprint(BlockDraft(LOCATOR, "x", {})) != get_fingerprint(BlockDraft(LOCATOR, "y", {}))


def test_the_fingerprint_changes_when_the_metadata_changes() -> None:
    assert get_fingerprint(BlockDraft(LOCATOR, "x", {"a": 1})) != get_fingerprint(BlockDraft(LOCATOR, "x", {"a": 2}))


def test_a_block_with_no_data_differs_from_one_with_empty_data() -> None:
    assert get_fingerprint(BlockDraft(LOCATOR, None, {})) != get_fingerprint(BlockDraft(LOCATOR, "", {}))


def test_the_fingerprint_does_not_depend_on_the_locator() -> None:
    other = "block-v1:Org+N+R+type@html+block@other"

    assert get_fingerprint(BlockDraft(LOCATOR, "x", {})) == get_fingerprint(BlockDraft(other, "x", {}))
