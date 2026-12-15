"""Tests for attaching a file from Studio: the upload route with a Studio session's token, from Studio's origin."""

import json
from collections.abc import Generator
from unittest.mock import MagicMock, patch

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from httpx import AsyncClient
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.testing import mock_http_session
from sparkth.plugins.openedx.tests.studio_helpers import (
    COMPLETE_TURN,
    CONVERSATIONS_URL,
    COURSE_KEY,
    GET_PROVIDER,
    SITE_ID,
    STUDIO_ORIGIN,
    generate_signing_key,
    get_access_body,
    get_context,
    get_site,
    get_turn_answer,
    get_turn_body,
    seed_key,
    sign_author_token,
)

SESSION_URL = "/api/v1/openedx/studio/session"
UPLOAD_URL = "/api/v1/parser/upload"

# existing_user seeds the default roles and takes user id 1, so the author's account is a second user.
pytestmark = pytest.mark.usefixtures(
    "existing_user", "fake_redis", "no_real_model", "studio_sessions_on", "finished_turn_tasks"
)


@pytest.fixture(scope="module")
def signing_key() -> rsa.RSAPrivateKey:
    return generate_signing_key()


@pytest.fixture(autouse=True)
async def registered_site(session: AsyncSession, signing_key: rsa.RSAPrivateKey) -> None:
    session.add(get_site(signing_key))
    await session.commit()


@pytest.fixture
def studio() -> Generator[MagicMock]:
    """Studio answering the access check with an author who may write."""
    http = mock_http_session(json.dumps(get_access_body()))
    with patch("sparkth.lib.http.ClientSession", return_value=http):
        yield http


async def open_session(client: AsyncClient, signing_key: rsa.RSAPrivateKey) -> tuple[dict[str, str], int]:
    """Open a Studio session for a new author; return the headers Studio's browser sends and the author's id."""
    body = {"site_id": SITE_ID, "course_key": COURSE_KEY, "token": sign_author_token(signing_key)}
    response = await client.post(SESSION_URL, json=body)
    assert response.status_code == 200, response.text
    headers = {"Authorization": f"Bearer {response.json()['access_token']}", "Origin": STUDIO_ORIGIN}
    return headers, int(response.json()["user"]["id"])


@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("POST", UPLOAD_URL),
        ("POST", CONVERSATIONS_URL),
        ("GET", f"{CONVERSATIONS_URL}/01a27930-6428-7b63-8c73-5391737e3352/uploaded-files"),
        ("DELETE", f"{CONVERSATIONS_URL}/01a27930-6428-7b63-8c73-5391737e3352/uploaded-files/notes.txt"),
        ("POST", "/api/v1/openedx/studio/changes/undo"),
    ],
    ids=["upload", "turn", "list-uploaded-files", "remove-uploaded-file", "undo"],
)
async def test_studios_browser_may_send_its_token_to_the_routes_it_uses(
    client: AsyncClient, method: str, url: str
) -> None:
    preflight = {
        "Origin": STUDIO_ORIGIN,
        "Access-Control-Request-Method": method,
        "Access-Control-Request-Headers": "authorization,content-type",
    }

    response = await client.options(url, headers=preflight)

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == STUDIO_ORIGIN
    assert method in response.headers["access-control-allow-methods"]
    allowed = response.headers["access-control-allow-headers"].lower()
    assert "authorization" in allowed and "content-type" in allowed


@pytest.mark.usefixtures("studio")
async def test_a_new_studio_author_uploads_a_file_from_studios_origin_and_gets_its_text(
    client: AsyncClient, signing_key: rsa.RSAPrivateKey
) -> None:
    headers, _user_id = await open_session(client, signing_key)
    files = {"file": ("notes.txt", b"Cells make ATP.", "text/plain")}

    response = await client.post(UPLOAD_URL, files=files, headers=headers)

    assert response.status_code == 200, response.text
    assert response.json() == {"filename": "notes.txt", "length": 15, "text": "Cells make ATP."}
    assert response.headers["access-control-allow-origin"] == STUDIO_ORIGIN


@pytest.mark.usefixtures("studio")
async def test_an_uploaded_file_is_attached_to_a_studio_turn_and_kept_with_the_conversation(
    client: AsyncClient, session: AsyncSession, signing_key: rsa.RSAPrivateKey
) -> None:
    headers, user_id = await open_session(client, signing_key)
    uploaded = [{"name": "notes.txt", "text": "Cells make ATP.", "size": 15}]
    body = get_turn_body(await seed_key(session, user_id), context=get_context(), files=uploaded)

    with patch(GET_PROVIDER, MagicMock()), patch(COMPLETE_TURN, return_value=get_turn_answer()):
        turn = await client.post(CONVERSATIONS_URL, json=body, headers=headers)

    assert turn.status_code == 200, turn.text
    listed = await client.get(f"{CONVERSATIONS_URL}/{turn.json()['conversation_id']}/uploaded-files", headers=headers)
    assert listed.json() == [{"name": "notes.txt", "size": 15}]
    assert listed.headers["access-control-allow-origin"] == STUDIO_ORIGIN
