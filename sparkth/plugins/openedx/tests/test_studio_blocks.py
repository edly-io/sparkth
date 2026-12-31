"""Studio requests that read a block's draft and the fingerprint of what they read."""

import hashlib
import json
import re
import urllib.parse
from typing import Any
from unittest.mock import AsyncMock, call

import pytest

from sparkth.lib.exceptions import LMSRequestError
from sparkth.lib.testing import FakeRedis
from sparkth.plugins.openedx.studio.blocks import BlockDraft, get_block_draft, get_fingerprint, update_xblock_content
from sparkth.plugins.openedx.tests.conftest import (
    COURSE_ID,
    STUDIO_URL,
    TOKEN,
    create_studio_client,
    http_response,
    http_session,
)

LOCATOR = "block-v1:Org+N+R+type@html+block@intro"
ENDPOINT = f"api/contentstore/v0/xblock/{COURSE_ID}/block-v1%3AOrg%2BN%2BR%2Btype%40html%2Bblock%40intro"


async def read(session: Any) -> BlockDraft:
    """Read the draft of ``LOCATOR`` through a client that talks to ``session``."""
    async with create_studio_client(session) as client:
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


async def test_a_block_whose_content_studio_cannot_render_is_reported_by_name(fake_redis: FakeRedis) -> None:
    session = http_session(TOKEN, http_response(500, "<html>Server error</html>"))

    with pytest.raises(LMSRequestError, match=re.escape(f"could not read the draft of {LOCATOR}")) as exc:
        await read(session)

    assert exc.value.status_code == 500
    assert "<html>" not in exc.value.message


async def test_a_block_studio_refuses_to_show_keeps_its_status_and_reason(fake_redis: FakeRedis) -> None:
    session = http_session(TOKEN, http_response(403, json.dumps({"message": "No access"})))

    with pytest.raises(LMSRequestError) as exc:
        await read(session)

    assert (exc.value.status_code, exc.value.message) == (403, "No access")


def test_the_fingerprint_is_the_digest_of_the_data_and_metadata() -> None:
    draft = BlockDraft(LOCATOR, "<p>Hi</p>", {"b": 1, "a": {"y": 2, "x": 3}})
    body = json.dumps({"data": "<p>Hi</p>", "metadata": {"a": {"x": 3, "y": 2}, "b": 1}}, sort_keys=True)

    assert get_fingerprint(draft, COURSE_ID) == hashlib.sha256(body.encode()).hexdigest()


def test_the_fingerprint_ignores_metadata_key_order() -> None:
    first = BlockDraft(LOCATOR, "x", {"a": 1, "b": {"c": 1, "d": 2}})
    second = BlockDraft(LOCATOR, "x", {"b": {"d": 2, "c": 1}, "a": 1})

    assert get_fingerprint(first, COURSE_ID) == get_fingerprint(second, COURSE_ID)


def test_the_fingerprint_changes_when_the_data_changes() -> None:
    assert get_fingerprint(BlockDraft(LOCATOR, "x", {}), COURSE_ID) != get_fingerprint(
        BlockDraft(LOCATOR, "y", {}), COURSE_ID
    )


def test_the_fingerprint_changes_when_the_metadata_changes() -> None:
    first = BlockDraft(LOCATOR, "x", {"a": 1})
    second = BlockDraft(LOCATOR, "x", {"a": 2})

    assert get_fingerprint(first, COURSE_ID) != get_fingerprint(second, COURSE_ID)


def test_a_block_with_no_data_differs_from_one_with_empty_data() -> None:
    assert get_fingerprint(BlockDraft(LOCATOR, None, {}), COURSE_ID) != get_fingerprint(
        BlockDraft(LOCATOR, "", {}), COURSE_ID
    )


def test_the_fingerprint_does_not_depend_on_the_locator() -> None:
    other = "block-v1:Org+N+R+type@html+block@other"

    assert get_fingerprint(BlockDraft(LOCATOR, "x", {}), COURSE_ID) == get_fingerprint(
        BlockDraft(other, "x", {}), COURSE_ID
    )


DIGEST = "0123456789abcdef0123456789abcdef"
IMAGE = "asset-v1:Org+N+R+type@asset+block/a.png"


@pytest.mark.parametrize(
    "url",
    [
        f"/{IMAGE}",
        f"/assets/courseware/v1/{DIGEST}/{IMAGE}",
        f"//cdn.example.com/assets/courseware/v1/ffffffffffffffffffffffffffffffff/{IMAGE}",
        "/static/a.png",
    ],
)
def test_the_fingerprint_ignores_what_studio_derives_when_it_renders_a_file_url(url: str) -> None:
    """The digest, the CDN host and the lock state change with the file, not with the author's edit."""
    plain = BlockDraft(LOCATOR, '<img src="/static/a.png"/>', {})

    assert get_fingerprint(BlockDraft(LOCATOR, f'<img src="{url}"/>', {}), COURSE_ID) == get_fingerprint(
        plain, COURSE_ID
    )


def test_the_fingerprint_changes_when_the_file_shown_changes() -> None:
    first = BlockDraft(LOCATOR, f'<img src="/assets/courseware/v1/{DIGEST}/{IMAGE}"/>', {})
    second = BlockDraft(LOCATOR, f'<img src="/assets/courseware/v1/{DIGEST}/{IMAGE.replace("a.png", "b.png")}"/>', {})

    assert get_fingerprint(first, COURSE_ID) != get_fingerprint(second, COURSE_ID)


def test_the_fingerprint_keeps_the_files_of_another_course() -> None:
    other = BlockDraft(LOCATOR, f'<img src="/assets/courseware/v1/{DIGEST}/{IMAGE.replace("N+R", "N+X")}"/>', {})
    plain = BlockDraft(LOCATOR, '<img src="/static/a.png"/>', {})

    assert get_fingerprint(other, COURSE_ID) != get_fingerprint(plain, COURSE_ID)


async def test_fields_to_clear_are_sent_as_the_nullout_list_beside_the_metadata() -> None:
    """Studio sets a field to None only through ``nullout``; a None inside ``metadata`` reverts it to its default."""
    client = AsyncMock()
    client.studio_url = STUDIO_URL

    await update_xblock_content(client, COURSE_ID, LOCATOR, None, {"a": 1}, nullout=["submission_due"])

    assert client.patch.await_args == call(STUDIO_URL, ENDPOINT, {"metadata": {"a": 1}, "nullout": ["submission_due"]})


async def test_an_update_with_no_fields_to_clear_has_no_nullout() -> None:
    """Positive control of the nullout test: the same update without it sends the metadata alone."""
    client = AsyncMock()
    client.studio_url = STUDIO_URL

    await update_xblock_content(client, COURSE_ID, LOCATOR, None, {"a": 1})

    assert client.patch.await_args == call(STUDIO_URL, ENDPOINT, {"metadata": {"a": 1}})


async def test_fields_to_clear_alone_are_an_update() -> None:
    client = AsyncMock()
    client.studio_url = STUDIO_URL

    await update_xblock_content(client, COURSE_ID, LOCATOR, None, None, nullout=["submission_due"])

    assert client.patch.await_args == call(STUDIO_URL, ENDPOINT, {"nullout": ["submission_due"]})
