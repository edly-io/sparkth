"""Tests for undoing what a Compose reply created in a course, from a Studio session.

Compose is driven through its REST routes only, as Studio drives it.
"""

import json
from functools import partial
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import quote, unquote

import pytest
from httpx import AsyncClient
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.security import create_access_token
from sparkth.lib.testing import grant_global_permission, make_user
from sparkth.plugins.compose.lib.studio import BlockChange, get_studio_turn_or_none
from sparkth.plugins.openedx.config import get_openedx_settings
from sparkth.plugins.openedx.models import OpenEdxIdentity, OpenEdxSite
from sparkth.plugins.openedx.studio.access import CourseAccess
from sparkth.plugins.openedx.studio.cache import store_author_token, store_course_access
from sparkth.plugins.openedx.studio.session import STUDIO_SITE_CLAIM
from sparkth.plugins.openedx.tests.conftest import http_response
from sparkth.plugins.openedx.tests.studio_helpers import (
    AUTHOR_ID,
    AUTHOR_TOKEN,
    COMPLETE_TURN,
    CONVERSATIONS_URL,
    COURSE_KEY,
    GET_PROVIDER,
    SITE_ID,
    STUDIO,
    UNIT,
    get_access_body,
    get_context,
    get_headers,
    get_studio_http,
    get_turn_answer,
    get_turn_body,
    open_session,
    seed_key,
)

UNDO_URL = "/api/v1/openedx/studio/changes/undo"
COURSE_BLOCK = "block-v1:Acme+BIO101+2027+type@course+block@course"
SECTION = "block-v1:Acme+BIO101+2027+type@chapter+block@s1"
SUBSECTION = "block-v1:Acme+BIO101+2027+type@sequential+block@q1"
NEW_UNIT = "block-v1:Acme+BIO101+2027+type@vertical+block@v1"
HTML = "block-v1:Acme+BIO101+2027+type@html+block@h1"
OTHER_HTML = "block-v1:Acme+BIO101+2027+type@html+block@h2"
NEVER_CREATED = "block-v1:Acme+BIO101+2027+type@html+block@authors-own"
NOT_CREATED_HERE = "Compose did not create this block in this reply."

# existing_user seeds the default roles and the author's account, user 1.
pytestmark = pytest.mark.usefixtures(
    "existing_user", "fake_redis", "no_real_model", "studio_sessions_on", "finished_turn_tasks", "studio_author"
)


def get_change(locator: str, parent: str, block_type: str = "html", action: str = "created") -> BlockChange:
    """A change a reply lists for ``locator`` under ``parent``."""
    return BlockChange.model_validate(
        {
            "action": action,
            "locator": locator,
            "block_type": block_type,
            "display_name": block_type.title(),
            "parent_locator": parent,
            "course_key": COURSE_KEY,
        }
    )


# What Studio holds once the reply has built its section: each block inside the one before it.
BUILT_TREE = {SECTION: [SUBSECTION], SUBSECTION: [NEW_UNIT], NEW_UNIT: [HTML]}

# A section the reply built from the top down, each block inside the one before it.
BUILT_SECTION = [
    get_change(SECTION, COURSE_BLOCK, "chapter"),
    get_change(SUBSECTION, SECTION, "sequential"),
    get_change(NEW_UNIT, SUBSECTION, "vertical"),
    get_change(HTML, NEW_UNIT),
]


async def answer_after_writing(
    changes: list[BlockChange], messages: list[dict[str, Any]], provider: Any, max_tool_executions: int, **planner: Any
) -> dict[str, Any]:
    """Stand in for the turn's run with one whose tools wrote ``changes`` to the course."""
    studio_turn = get_studio_turn_or_none()
    assert studio_turn is not None
    studio_turn.changes.extend(changes)
    return get_turn_answer()


async def seed_reply(
    client: AsyncClient,
    headers: dict[str, str],
    key_id: int,
    changes: list[BlockChange],
    conversation_id: str | None = None,
) -> tuple[str, int]:
    """Run a turn sent from the outline page whose reply lists ``changes``; return its conversation and message ids."""
    url = f"{CONVERSATIONS_URL}/{conversation_id}/turns" if conversation_id else CONVERSATIONS_URL
    body = get_turn_body(key_id, context=get_context(surface="outline", block_key=None))
    with patch(GET_PROVIDER, MagicMock()), patch(COMPLETE_TURN, partial(answer_after_writing, changes)):
        response = await client.post(url, json=body, headers=headers)
    assert response.status_code == 200, response.text
    conversation = str(response.json()["conversation_id"])
    detail = await client.get(f"{CONVERSATIONS_URL}/{conversation}", headers=headers)
    return conversation, int(detail.json()["messages"][-1]["id"])


def get_undo_body(conversation_id: str, message_id: int, *locators: str) -> dict[str, Any]:
    return {"conversation_id": conversation_id, "message_id": message_id, "locators": list(locators)}


def get_delete_url(locator: str) -> str:
    return f"{STUDIO}/api/contentstore/v0/xblock/{COURSE_KEY}/{quote(locator, safe='')}"


class FakeStudio:
    """Studio's side of an undo: what each block holds now, and what Studio answers when asked to delete it.

    Attributes:
        children: The blocks each block holds, by usage key. A block that is not listed holds none.
        delete_statuses: The status Studio answers a block's deletion with; 204 when the block is not listed.
        deleted: The blocks Studio was asked to delete, in order.
        authorizations: The Authorization header of each request, in order.
    """

    def __init__(
        self, children: dict[str, list[str]] | None = None, delete_statuses: dict[str, int] | None = None
    ) -> None:
        self.children = {parent: list(inside) for parent, inside in (children or {}).items()}
        self.delete_statuses = delete_statuses or {}
        self.deleted: list[str] = []
        self.authorizations: list[str] = []
        self.closed = False
        self.close = AsyncMock()

    def request(self, method: str, url: str, **kwargs: Any) -> AsyncMock:
        """Answer a listing of a block's children, or the deletion of a block; any other request fails the test."""
        self.authorizations.append(kwargs["headers"]["Authorization"])
        if str(method) == "GET" and url.endswith("/children"):
            locator = unquote(url.removesuffix("/children").rsplit("/", 1)[-1])
            listed = [{"block_id": child, "name": "Block"} for child in self.children.get(locator, [])]
            return http_response(200, json.dumps({"children": listed}))
        assert str(method) == "DELETE", (method, url)
        locator = unquote(url.rsplit("/", 1)[-1])
        self.deleted.append(locator)
        status = self.delete_statuses.get(locator, 204)
        if status < 300:
            for inside in self.children.values():
                if locator in inside:
                    inside.remove(locator)
        return http_response(status, "")


def get_deleted(http: FakeStudio | MagicMock) -> list[str]:
    """The URL of every block Studio was asked to delete, in order."""
    if isinstance(http, FakeStudio):
        return [get_delete_url(locator) for locator in http.deleted]
    return [str(call.args[1]) for call in http.request.call_args_list if str(call.args[0]) == "DELETE"]


def get_statuses(response: Any) -> dict[str, str]:
    return {result["locator"]: result["status"] for result in response.json()["results"]}


def get_undone(change_set: list[dict[str, Any]]) -> dict[str, bool]:
    return {change["locator"]: change["undone"] for change in change_set}


@pytest.fixture
async def key_id(session: AsyncSession) -> int:
    """An AI key of the author."""
    return await seed_key(session, AUTHOR_ID)


class TestCreatedBlocksAreRemoved:
    async def test_a_created_block_is_deleted_in_studio_and_marked_undone(
        self, client: AsyncClient, key_id: int
    ) -> None:
        headers = await open_session()
        conversation_id, message_id = await seed_reply(
            client, headers, key_id, [get_change(HTML, UNIT), get_change(OTHER_HTML, UNIT)]
        )
        http = FakeStudio()

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            response = await client.post(
                UNDO_URL, json=get_undo_body(conversation_id, message_id, HTML), headers=headers
            )

        assert response.status_code == 200, response.text
        assert response.json()["results"] == [{"locator": HTML, "status": "undone", "detail": None}]
        assert get_undone(response.json()["change_set"]) == {HTML: True, OTHER_HTML: False}
        assert get_deleted(http) == [get_delete_url(HTML)]
        assert http.authorizations[-1] == f"Jwt {AUTHOR_TOKEN}"
        reloaded = await client.get(f"{CONVERSATIONS_URL}/{conversation_id}", headers=headers)
        assert get_undone(reloaded.json()["messages"][-1]["change_set"]) == {HTML: True, OTHER_HTML: False}

    async def test_children_are_deleted_before_their_parents_whatever_order_is_asked_for(
        self, client: AsyncClient, key_id: int
    ) -> None:
        headers = await open_session()
        conversation_id, message_id = await seed_reply(client, headers, key_id, BUILT_SECTION)
        http = FakeStudio(BUILT_TREE)
        body = get_undo_body(conversation_id, message_id, SECTION, HTML, SUBSECTION, NEW_UNIT)

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            response = await client.post(UNDO_URL, json=body, headers=headers)

        assert get_deleted(http) == [get_delete_url(block) for block in (HTML, NEW_UNIT, SUBSECTION, SECTION)]
        assert [result["locator"] for result in response.json()["results"]] == [SECTION, HTML, SUBSECTION, NEW_UNIT]
        assert set(get_statuses(response).values()) == {"undone"}

    async def test_undoing_a_parent_marks_what_the_reply_created_inside_it_as_undone_too(
        self, client: AsyncClient, key_id: int
    ) -> None:
        headers = await open_session()
        conversation_id, message_id = await seed_reply(client, headers, key_id, BUILT_SECTION)
        http = FakeStudio(BUILT_TREE)

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            first = await client.post(
                UNDO_URL, json=get_undo_body(conversation_id, message_id, SECTION), headers=headers
            )
            again = await client.post(
                UNDO_URL, json=get_undo_body(conversation_id, message_id, HTML, SECTION), headers=headers
            )

        assert get_statuses(first) == {SECTION: "undone"}
        assert set(get_undone(first.json()["change_set"]).values()) == {True}
        assert get_statuses(again) == {HTML: "already_gone", SECTION: "already_gone"}
        assert get_deleted(http) == [get_delete_url(SECTION)]

    async def test_a_block_studio_no_longer_has_counts_as_gone(self, client: AsyncClient, key_id: int) -> None:
        headers = await open_session()
        conversation_id, message_id = await seed_reply(client, headers, key_id, [get_change(HTML, UNIT)])
        http = FakeStudio(delete_statuses={HTML: 404})

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            response = await client.post(
                UNDO_URL, json=get_undo_body(conversation_id, message_id, HTML), headers=headers
            )

        assert get_statuses(response) == {HTML: "already_gone"}
        assert get_undone(response.json()["change_set"]) == {HTML: True}

    async def test_a_block_studio_fails_to_delete_is_reported_and_the_rest_still_go(
        self, client: AsyncClient, key_id: int
    ) -> None:
        headers = await open_session()
        conversation_id, message_id = await seed_reply(
            client, headers, key_id, [get_change(HTML, UNIT), get_change(OTHER_HTML, UNIT)]
        )
        http = FakeStudio(delete_statuses={HTML: 500})
        body = get_undo_body(conversation_id, message_id, HTML, OTHER_HTML)

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            response = await client.post(UNDO_URL, json=body, headers=headers)

        assert response.status_code == 200
        failed, undone = response.json()["results"]
        assert (failed["locator"], failed["status"]) == (HTML, "failed")
        assert failed["detail"] == "Studio could not remove this block. Try again, or delete it in Studio."
        assert (undone["locator"], undone["status"]) == (OTHER_HTML, "undone")
        assert get_undone(response.json()["change_set"]) == {HTML: False, OTHER_HTML: True}

    async def test_a_session_studio_no_longer_accepts_fails_the_blocks_and_ends(
        self, client: AsyncClient, key_id: int
    ) -> None:
        headers = await open_session()
        conversation_id, message_id = await seed_reply(
            client, headers, key_id, [get_change(HTML, UNIT), get_change(OTHER_HTML, UNIT)]
        )
        http = FakeStudio(delete_statuses={HTML: 401, OTHER_HTML: 401})
        body = get_undo_body(conversation_id, message_id, HTML, OTHER_HTML)

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            response = await client.post(UNDO_URL, json=body, headers=headers)

        assert response.status_code == 200
        assert get_statuses(response) == {HTML: "failed", OTHER_HTML: "failed"}
        assert {result["detail"] for result in response.json()["results"]} == {
            "Your Studio session has expired. Send your message again."
        }
        assert len(get_deleted(http)) == 1


class TestOnlyWhatTheReplyCreatedIsEverDeleted:
    HOLDS_OTHER_CONTENT = (
        "This block now holds content that this reply did not create. Remove it in Studio if you still want it gone."
    )

    async def test_a_container_that_holds_only_what_the_reply_created_is_deleted(
        self, client: AsyncClient, key_id: int
    ) -> None:
        headers = await open_session()
        conversation_id, message_id = await seed_reply(client, headers, key_id, BUILT_SECTION)
        studio = FakeStudio(BUILT_TREE)

        with patch("sparkth.lib.http.ClientSession", return_value=studio):
            response = await client.post(
                UNDO_URL, json=get_undo_body(conversation_id, message_id, SECTION), headers=headers
            )

        assert get_statuses(response) == {SECTION: "undone"}
        assert studio.deleted == [SECTION]

    @pytest.mark.parametrize("holder", [SECTION, SUBSECTION, NEW_UNIT], ids=["section", "subsection", "unit"])
    async def test_a_container_the_author_added_a_block_to_is_not_deleted_at_any_depth(
        self, client: AsyncClient, key_id: int, holder: str
    ) -> None:
        headers = await open_session()
        conversation_id, message_id = await seed_reply(client, headers, key_id, BUILT_SECTION)
        tree = {**BUILT_TREE, holder: [*BUILT_TREE[holder], NEVER_CREATED]}
        studio = FakeStudio(tree)

        with patch("sparkth.lib.http.ClientSession", return_value=studio):
            response = await client.post(
                UNDO_URL, json=get_undo_body(conversation_id, message_id, SECTION), headers=headers
            )

        [result] = response.json()["results"]
        assert (result["status"], result["detail"]) == ("failed", self.HOLDS_OTHER_CONTENT)
        assert studio.deleted == []
        assert set(get_undone(response.json()["change_set"]).values()) == {False}

    async def test_a_container_a_later_reply_added_a_block_to_is_not_deleted(
        self, client: AsyncClient, key_id: int
    ) -> None:
        headers = await open_session()
        conversation_id, message_id = await seed_reply(client, headers, key_id, BUILT_SECTION)
        await seed_reply(client, headers, key_id, [get_change(OTHER_HTML, NEW_UNIT)], conversation_id)
        studio = FakeStudio({**BUILT_TREE, NEW_UNIT: [HTML, OTHER_HTML]})

        with patch("sparkth.lib.http.ClientSession", return_value=studio):
            response = await client.post(
                UNDO_URL, json=get_undo_body(conversation_id, message_id, NEW_UNIT, HTML), headers=headers
            )

        assert get_statuses(response) == {NEW_UNIT: "failed", HTML: "undone"}
        assert studio.deleted == [HTML]
        assert get_undone(response.json()["change_set"])[NEW_UNIT] is False

    async def test_a_container_whose_content_studio_cannot_list_is_not_deleted(
        self, client: AsyncClient, key_id: int
    ) -> None:
        headers = await open_session()
        conversation_id, message_id = await seed_reply(client, headers, key_id, [get_change(NEW_UNIT, SUBSECTION)])
        http = get_studio_http(http_response(500, "boom"))

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            response = await client.post(
                UNDO_URL, json=get_undo_body(conversation_id, message_id, NEW_UNIT), headers=headers
            )

        assert get_statuses(response) == {NEW_UNIT: "failed"}
        assert get_deleted(http) == []

    async def test_a_block_the_reply_does_not_list_is_rejected_and_never_deleted(
        self, client: AsyncClient, key_id: int
    ) -> None:
        headers = await open_session()
        conversation_id, message_id = await seed_reply(client, headers, key_id, [get_change(HTML, UNIT)])
        http = FakeStudio()
        body = get_undo_body(conversation_id, message_id, NEVER_CREATED, UNIT, HTML)

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            response = await client.post(UNDO_URL, json=body, headers=headers)

        assert response.status_code == 200
        assert get_statuses(response) == {NEVER_CREATED: "not_in_change_set", UNIT: "not_in_change_set", HTML: "undone"}
        assert response.json()["results"][0]["detail"] == NOT_CREATED_HERE
        assert get_deleted(http) == [get_delete_url(HTML)]

    async def test_a_block_the_reply_changed_but_did_not_create_is_never_deleted(
        self, client: AsyncClient, key_id: int
    ) -> None:
        headers = await open_session()
        updated = get_change(HTML, UNIT, action="updated")
        conversation_id, message_id = await seed_reply(client, headers, key_id, [updated])
        http = FakeStudio()

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            response = await client.post(
                UNDO_URL, json=get_undo_body(conversation_id, message_id, HTML), headers=headers
            )

        assert get_statuses(response) == {HTML: "not_in_change_set"}
        assert get_deleted(http) == []

    async def test_a_block_another_reply_of_the_conversation_created_is_never_deleted(
        self, client: AsyncClient, key_id: int
    ) -> None:
        headers = await open_session()
        conversation_id, first_message = await seed_reply(client, headers, key_id, [get_change(HTML, UNIT)])
        await seed_reply(client, headers, key_id, [get_change(OTHER_HTML, UNIT)], conversation_id)
        http = FakeStudio()

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            response = await client.post(
                UNDO_URL, json=get_undo_body(conversation_id, first_message, OTHER_HTML), headers=headers
            )

        assert get_statuses(response) == {OTHER_HTML: "not_in_change_set"}
        assert get_deleted(http) == []

    async def test_a_reply_of_another_conversation_is_not_found_and_nothing_is_deleted(
        self, client: AsyncClient, key_id: int
    ) -> None:
        headers = await open_session()
        conversation_id, _message_id = await seed_reply(client, headers, key_id, [get_change(HTML, UNIT)])
        _other_conversation, other_message = await seed_reply(client, headers, key_id, [get_change(OTHER_HTML, UNIT)])
        http = FakeStudio()

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            response = await client.post(
                UNDO_URL, json=get_undo_body(conversation_id, other_message, OTHER_HTML), headers=headers
            )

        assert response.status_code == 404
        assert response.json() == {"detail": "No changes were found for this reply."}
        assert get_deleted(http) == []

    async def test_another_authors_reply_is_not_found_and_nothing_is_deleted(
        self, client: AsyncClient, session: AsyncSession, key_id: int
    ) -> None:
        headers = await open_session()
        conversation_id, message_id = await seed_reply(client, headers, key_id, [get_change(HTML, UNIT)])
        other = await make_user(session, "author2")
        assert other.id is not None
        await grant_global_permission(session, other.id, "plugin.use")
        session.add(OpenEdxIdentity(site_id=SITE_ID, lms_user_id=43, user_id=other.id, lms_username="author2"))
        await session.commit()
        await store_author_token("author2-jwt", other.id, SITE_ID, 3000)
        await store_course_access(CourseAccess.model_validate(get_access_body(lms_user_id=43)), other.id, SITE_ID)
        other_headers = {
            "Authorization": f"Bearer {create_access_token({'sub': 'author2', STUDIO_SITE_CLAIM: SITE_ID})}"
        }
        http = FakeStudio()

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            response = await client.post(
                UNDO_URL, json=get_undo_body(conversation_id, message_id, HTML), headers=other_headers
            )

        assert response.status_code == 404
        assert get_deleted(http) == []


class TestWhoMayUndo:
    async def undo(self, client: AsyncClient, headers: dict[str, str], conversation_id: str, message_id: int) -> Any:
        """Ask to undo the reply's html block, with Studio ready to delete it."""
        self.http = FakeStudio()
        with patch("sparkth.lib.http.ClientSession", return_value=self.http):
            return await client.post(UNDO_URL, json=get_undo_body(conversation_id, message_id, HTML), headers=headers)

    async def test_a_plain_login_cannot_undo(self, client: AsyncClient, key_id: int) -> None:
        headers = await open_session()
        conversation_id, message_id = await seed_reply(client, headers, key_id, [get_change(HTML, UNIT)])

        response = await self.undo(client, get_headers(None), conversation_id, message_id)

        assert response.status_code == 403
        assert response.json() == {"detail": "Changes can only be undone from Open edX Studio."}
        assert get_deleted(self.http) == []

    async def test_a_session_without_its_author_token_has_expired(
        self, client: AsyncClient, key_id: int, fake_redis: Any
    ) -> None:
        headers = await open_session()
        conversation_id, message_id = await seed_reply(client, headers, key_id, [get_change(HTML, UNIT)])
        fake_redis.store.clear()

        response = await self.undo(client, headers, conversation_id, message_id)

        assert response.status_code == 401
        assert response.json() == {"detail": "Your Studio session has expired. Send your message again."}
        assert get_deleted(self.http) == []

    async def test_a_session_of_another_site_finds_no_changes(
        self, client: AsyncClient, session: AsyncSession, key_id: int
    ) -> None:
        headers = await open_session()
        conversation_id, message_id = await seed_reply(client, headers, key_id, [get_change(HTML, UNIT)])
        site = await session.get(OpenEdxSite, SITE_ID)
        assert site is not None
        session.add(OpenEdxSite(**{**site.model_dump(), "id": "edly-other"}))
        await session.commit()
        await store_author_token(AUTHOR_TOKEN, AUTHOR_ID, "edly-other", 3000)

        response = await self.undo(client, get_headers("edly-other"), conversation_id, message_id)

        assert response.status_code == 404
        assert response.json() == {"detail": "No changes were found for this reply."}
        assert get_deleted(self.http) == []

    @pytest.mark.parametrize(
        ("studio_status", "overrides", "status", "detail"),
        [
            (403, {}, 403, "You need edit access to this course"),
            (200, {"enabled": False}, 409, "Compose is switched off for this course"),
            (500, {}, 502, "Studio could not confirm your access to this course"),
        ],
        ids=["access-lost", "compose-off", "studio-down"],
    )
    async def test_an_author_who_may_no_longer_use_compose_in_the_course_cannot_undo(
        self,
        client: AsyncClient,
        key_id: int,
        fake_redis: Any,
        studio_status: int,
        overrides: dict[str, Any],
        status: int,
        detail: str,
    ) -> None:
        headers = await open_session()
        conversation_id, message_id = await seed_reply(client, headers, key_id, [get_change(HTML, UNIT)])
        fake_redis.store.clear()
        await store_author_token(AUTHOR_TOKEN, AUTHOR_ID, SITE_ID, 3000)
        http = get_studio_http(http_response(studio_status, json.dumps(get_access_body(**overrides))))

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            response = await client.post(
                UNDO_URL, json=get_undo_body(conversation_id, message_id, HTML), headers=headers
            )

        assert response.status_code == status
        assert response.json() == {"detail": detail}
        assert [str(call.args[0]) for call in http.request.call_args_list] == ["GET"]

    async def test_nothing_is_undone_while_studio_sessions_are_switched_off(
        self, client: AsyncClient, key_id: int, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        headers = await open_session()
        conversation_id, message_id = await seed_reply(client, headers, key_id, [get_change(HTML, UNIT)])
        monkeypatch.setattr(get_openedx_settings(), "studio_sessions_enabled", False)

        response = await self.undo(client, headers, conversation_id, message_id)

        assert response.status_code == 404
        assert response.json() == {"detail": "Studio sessions are switched off"}
        assert get_deleted(self.http) == []

    @pytest.mark.parametrize(
        "locators",
        [[], ["h1"], ["block-v1:Acme+BIO101+2027+type@html+block@h1"] * 201],
        ids=["none", "not-a-usage-key", "too-many"],
    )
    async def test_a_request_that_does_not_fit_is_rejected(self, client: AsyncClient, locators: list[str]) -> None:
        headers = await open_session()
        body = {"conversation_id": "01a27930-6428-7b63-8c73-5391737e3352", "message_id": 1, "locators": locators}

        response = await client.post(UNDO_URL, json=body, headers=headers)

        assert response.status_code == 422
