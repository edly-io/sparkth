"""Studio requests that create a course run and change a course's details."""

import json
from unittest.mock import AsyncMock, patch

from sparkth.lib.testing import FakeRedis
from sparkth.plugins.openedx.client import OpenEdxClient
from sparkth.plugins.openedx.studio.courses import create_course_run, update_course_details
from sparkth.plugins.openedx.tests.conftest import OPENEDX_CONFIG, http_response, http_session

STUDIO_URL = str(OPENEDX_CONFIG.studio_url).rstrip("/")
COURSE_ID = "course-v1:Org+N+R"
TOKEN = '{"access_token": "tok-1"}'


def create_mock_client(details: dict[str, str | None]) -> AsyncMock:
    """Create a client whose course-details read returns ``details`` and whose write is accepted."""
    client = AsyncMock(spec=OpenEdxClient)
    client.studio_url = STUDIO_URL
    client.get.return_value = details
    client.put.return_value = {}
    return client


async def test_updating_course_details_keeps_the_fields_it_was_not_given(fake_redis: FakeRedis) -> None:
    """The endpoint is a PUT, so a partial body would wipe the other fields."""
    details = {"language": "en", "short_description": "Old", "effort": "2h"}
    session = http_session(TOKEN, http_response(200, json.dumps(details)), http_response(200, "{}"))

    with patch("sparkth.lib.http.ClientSession", return_value=session):
        async with OpenEdxClient(OPENEDX_CONFIG, 1) as client:
            await update_course_details(client, COURSE_ID, {"language": "fr"})

    put = session.request.call_args_list[1]
    assert put.args[0] == "PUT"
    assert put.kwargs["json"] == {"language": "fr", "short_description": "Old", "effort": "2h"}


async def test_updating_course_details_returns_studios_reply() -> None:
    client = create_mock_client({"language": "en"})
    client.put.return_value = {"language": "fr"}

    assert await update_course_details(client, COURSE_ID, {"language": "fr"}) == {"language": "fr"}


async def test_updating_course_details_talks_to_studio_not_the_lms() -> None:
    """Course details live in Studio, not at the LMS base URL the client is built against."""
    client = create_mock_client({"language": None})

    await update_course_details(client, COURSE_ID, {"language": "es"})

    assert client.get.call_args[0][0] == STUDIO_URL
    assert client.put.call_args[0][0] == STUDIO_URL


async def test_creating_a_course_run_returns_studios_reply(fake_redis: FakeRedis) -> None:
    reply = {"key": COURSE_ID, "id": COURSE_ID}
    session = http_session(TOKEN, http_response(200, json.dumps(reply)))

    with patch("sparkth.lib.http.ClientSession", return_value=session):
        async with OpenEdxClient(OPENEDX_CONFIG, 1) as client:
            created = await create_course_run(client, {"org": "Org", "number": "N", "run": "R"})

    assert created["key"] == COURSE_ID
    post = session.request.call_args
    assert post.args[1] == f"{STUDIO_URL}/api/v1/course_runs/"
