"""Studio requests that upload course files and the static paths they get."""

import json
from typing import Any

import aiohttp
import pytest

from sparkth.lib.exceptions import LMSRequestError
from sparkth.lib.testing import FakeRedis
from sparkth.plugins.openedx.exceptions import CourseFileNotUploaded
from sparkth.plugins.openedx.studio.assets import get_portable_data, upload_course_file
from sparkth.plugins.openedx.tests.conftest import (
    COURSE_ID,
    STUDIO_URL,
    TOKEN,
    create_studio_client,
    http_response,
    http_session,
)
from sparkth.plugins.storyboard.lib.types import CourseFile

FILE = CourseFile("12.7", "storyboard-12-7.png", "image/png", b"png-bytes")
STATIC_PATH = "/static/storyboard-12-7.png"


def create_upload_reply(asset: dict[str, str]) -> str:
    """Create the body Studio answers an upload with, around ``asset``."""
    return json.dumps({"asset": asset, "msg": "Upload completed"})


def get_form_fields(call: Any) -> dict[str, Any]:
    """Return the form a request call sent, as its field options, content type and value."""
    (options, headers, value), *rest = call.kwargs["data"]._fields
    assert not rest
    return {"name": options["name"], "filename": options["filename"], "type": headers["Content-Type"], "value": value}


async def upload(session: Any, file: CourseFile = FILE) -> str:
    """Upload ``file`` through a client that talks to ``session``."""
    async with create_studio_client(session) as client:
        return await upload_course_file(client, COURSE_ID, file)


async def test_a_course_file_is_uploaded_and_its_static_path_returned(fake_redis: FakeRedis) -> None:
    session = http_session(TOKEN, http_response(200, create_upload_reply({"portable_url": STATIC_PATH})))

    assert await upload(session) == STATIC_PATH

    post = session.request.call_args
    assert post.args[0] == "POST"
    assert post.args[1] == f"{STUDIO_URL}/api/contentstore/v0/file_assets/{COURSE_ID}"
    assert get_form_fields(post) == {
        "name": "file",
        "filename": "storyboard-12-7.png",
        "type": "image/png",
        "value": b"png-bytes",
    }
    assert "Content-Type" not in post.kwargs["headers"]


async def test_an_upload_is_sent_again_with_a_new_token_after_a_401(fake_redis: FakeRedis) -> None:
    reply = http_response(200, create_upload_reply({"portable_url": STATIC_PATH}))
    session = http_session(TOKEN, http_response(401, "expired"), reply)

    assert await upload(session) == STATIC_PATH

    first, second = session.request.call_args_list
    assert first.kwargs["data"] is not second.kwargs["data"]
    assert get_form_fields(second)["value"] == b"png-bytes"
    assert second.kwargs["headers"]["Authorization"] == "Jwt tok-1"


async def test_a_file_without_a_portable_url_gets_its_static_path_from_its_url(fake_redis: FakeRedis) -> None:
    asset = {"url": "/asset-v1:Org+N+R+type@asset+block@storyboard-12-7.png"}
    session = http_session(TOKEN, http_response(200, create_upload_reply(asset)))

    assert await upload(session) == STATIC_PATH


@pytest.mark.parametrize(
    "body",
    [
        "{}",
        json.dumps({"asset": "x"}),
        json.dumps({"asset": {}}),
        json.dumps({"asset": {"portable_url": ""}}),
        json.dumps({"asset": {"portable_url": 7}}),
        json.dumps({"asset": {"url": "/c4x/Org/N/asset/a.png"}}),
    ],
)
async def test_a_reply_without_a_usable_static_path_is_refused(fake_redis: FakeRedis, body: str) -> None:
    session = http_session(TOKEN, http_response(200, body))

    with pytest.raises(LMSRequestError) as exc:
        await upload(session)

    assert exc.value.url.endswith(f"api/contentstore/v0/file_assets/{COURSE_ID}")


async def test_a_file_studio_refuses_is_reported_with_studios_reason(fake_redis: FakeRedis) -> None:
    session = http_session(TOKEN, http_response(413, json.dumps({"error": "File x exceeds maximum size of 20 MB."})))

    with pytest.raises(LMSRequestError) as exc:
        await upload(session)

    assert exc.value.status_code == 413
    assert exc.value.message == "File x exceeds maximum size of 20 MB."


async def test_an_upload_that_never_reaches_studio_is_reported_as_a_request_error(fake_redis: FakeRedis) -> None:
    session = http_session(TOKEN, http_response(200, "{}"))
    session.request.side_effect = aiohttp.ClientConnectionError("down")

    with pytest.raises(LMSRequestError):
        await upload(session)


async def test_a_refusal_that_is_not_json_keeps_its_text(fake_redis: FakeRedis) -> None:
    session = http_session(TOKEN, http_response(502, "Bad gateway"))

    with pytest.raises(LMSRequestError) as exc:
        await upload(session)

    assert exc.value.message == "Bad gateway"


@pytest.mark.parametrize("mime_type", ["image/png", "image/jpeg", "image/gif", "image/webp", "IMAGE/PNG; q=1"])
async def test_an_image_of_an_allowed_type_is_sent(fake_redis: FakeRedis, mime_type: str) -> None:
    session = http_session(TOKEN, http_response(200, create_upload_reply({"portable_url": STATIC_PATH})))

    await upload(session, CourseFile("12.7", "a.img", mime_type, b"x"))

    assert get_form_fields(session.request.call_args)["type"] == mime_type.split(";")[0].strip().lower()


@pytest.mark.parametrize("mime_type", ["text/html", "image/svg+xml", "application/pdf", "image/png+xml", ""])
async def test_a_file_that_is_not_an_allowed_image_is_refused_before_it_is_sent(
    fake_redis: FakeRedis, mime_type: str
) -> None:
    session = http_session(TOKEN, http_response(200, create_upload_reply({"portable_url": STATIC_PATH})))

    with pytest.raises(CourseFileNotUploaded, match="storyboard-12-7.png"):
        await upload(session, CourseFile("12.7", "storyboard-12-7.png", mime_type, b"<script>"))

    assert session.request.call_count == 0


def test_asset_urls_of_the_course_become_static_paths() -> None:
    data = '<img src="/asset-v1:Org+N+R+type@asset+block@a.png">'

    assert get_portable_data(data, COURSE_ID) == '<img src="/static/a.png">'


def test_every_asset_url_of_the_course_becomes_a_static_path() -> None:
    data = (
        "<img src='/asset-v1:Org+N+R+type@asset+block@a.png'><a href=\"/asset-v1:Org+N+R+type@asset+block@b.pdf\">b</a>"
    )

    assert get_portable_data(data, COURSE_ID) == "<img src='/static/a.png'><a href=\"/static/b.pdf\">b</a>"


def test_asset_urls_of_another_course_are_left_alone() -> None:
    data = '<img src="/asset-v1:Org+N+Other+type@asset+block@a.png">'

    assert get_portable_data(data, COURSE_ID) == data


def test_a_course_id_is_matched_literally_not_as_a_pattern() -> None:
    data = '<img src="/asset-v1:OrgXN+R+type@asset+block@a.png">'

    assert get_portable_data(data, "course-v1:Org.N+R") == data
    assert get_portable_data(data.replace("OrgXN", "Org.N"), "course-v1:Org.N+R") == '<img src="/static/a.png">'


@pytest.mark.parametrize(
    "data",
    ['<img src="/static/a.png">', '<img src="/asset-v1:Org+N+R+type@html+block@a">', "no urls", ""],
)
def test_text_without_an_asset_url_of_the_course_is_left_alone(data: str) -> None:
    assert get_portable_data(data, COURSE_ID) == data


DIGEST = "0123456789abcdef0123456789abcdef"


@pytest.mark.parametrize(
    "url",
    [
        "/asset-v1:Org+N+R+type@asset+block/a.png",
        f"/assets/courseware/v1/{DIGEST}/asset-v1:Org+N+R+type@asset+block/a.png",
        f"//cdn.example.com/assets/courseware/v1/{DIGEST}/asset-v1:Org+N+R+type@asset+block/a.png",
        f"https://cdn.example.com/assets/courseware/v1/{DIGEST}/asset-v1:Org+N+R+type@asset+block@a.png",
        f"//cdn.example.com:8000/assets/courseware/v12/{DIGEST}/asset-v1:Org+N+R+type@asset+block/a.png",
        "/asset-v1:Org+N+R+type@asset+block/a.png?raw=1",
    ],
)
def test_every_form_studio_reads_an_asset_url_in_becomes_a_static_path(url: str) -> None:
    suffix = "?raw=1" if "?" in url else ""

    assert get_portable_data(f'<img src="{url}">', COURSE_ID) == f'<img src="/static/a.png{suffix}">'


def test_a_quoted_asset_name_becomes_the_name_it_was_uploaded_with() -> None:
    data = f'<img src="/assets/courseware/v1/{DIGEST}/asset-v1:Org+N+R+type@asset+block/D%C3%ADa_1.png">'

    assert get_portable_data(data, COURSE_ID) == '<img src="/static/Día_1.png">'


def test_a_page_as_studio_reads_it_back_is_rewritten_in_every_place() -> None:
    """Built from Studio's own output: the digest, an optional CDN host and ``block/`` in place of ``block@``."""
    read_back = (
        f'<p><img src="//cdn.example.com/assets/courseware/v1/{DIGEST}/'
        'asset-v1:Org+N+R+type@asset+block/a.png" alt="a"/></p>'
        f'<a href="/asset-v1:Org+N+R+type@asset+block/b.pdf">b</a><img src="/static/c.png"/>'
        f'<img src="/assets/courseware/v1/{DIGEST}/asset-v1:Org+N+Other+type@asset+block/d.png"/>'
    )

    assert get_portable_data(read_back, COURSE_ID) == (
        '<p><img src="/static/a.png" alt="a"/></p><a href="/static/b.pdf">b</a><img src="/static/c.png"/>'
        f'<img src="/assets/courseware/v1/{DIGEST}/asset-v1:Org+N+Other+type@asset+block/d.png"/>'
    )
