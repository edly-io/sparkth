"""Tests for Compose turns sent in a Studio session: what the session lets a turn do, end to end.

Compose is driven through its REST routes only, as Studio drives it.
"""

import asyncio
import json
from collections.abc import AsyncIterator, Iterator
from functools import partial
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from httpx import AsyncClient
from langchain_core.messages import AIMessage
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.encryption import get_encryption_service
from sparkth.lib.llm import BaseChatProvider, get_provider, small_model_for
from sparkth.lib.models import LLMConfig, User
from sparkth.lib.security import create_access_token
from sparkth.lib.settings import get_settings
from sparkth.lib.testing import ScriptedChatModel
from sparkth.plugins.openedx.agent import OPENEDX_AGENT
from sparkth.plugins.openedx.config import get_openedx_settings
from sparkth.plugins.openedx.models import OpenEdxIdentity, OpenEdxSite
from sparkth.plugins.openedx.studio.access import CourseAccess
from sparkth.plugins.openedx.studio.cache import store_author_token, store_course_access
from sparkth.plugins.openedx.studio.session import STUDIO_SITE_CLAIM
from sparkth.plugins.openedx.tests.conftest import http_response
from sparkth.plugins.openedx.tests.studio_helpers import (
    COURSE_KEY,
    SITE_ID,
    generate_signing_key,
    get_access_body,
    get_site,
)

CONVERSATIONS_URL = "/api/v1/compose/conversations"
GET_PROVIDER = "sparkth.plugins.compose.routes.utils.turn.get_provider"
COMPLETE_TURN = "sparkth.plugins.compose.routes.utils.turn.complete_turn"
AUTHOR = "existing-user"
AUTHOR_ID = 1
AUTHOR_TOKEN = "author-jwt"
SERVICE_USER_ID = 7
STUDIO = "https://studio.acme.example"
UNIT = "block-v1:Acme+BIO101+2027+type@vertical+block@unit1"
NEW_HTML = "block-v1:Acme+BIO101+2027+type@html+block@new"
SESSION_EXPIRED = "Your Studio session has expired. Send your message again."

# existing_user seeds the default roles and the author's account, user 1.
pytestmark = pytest.mark.usefixtures("existing_user", "fake_redis")


@pytest.fixture(autouse=True)
def no_real_model() -> Iterator[None]:
    """Keep every test away from a real model: a turn that reaches one fails, and no title is generated.

    A test that runs a turn patches the provider itself, inside this patch.
    """
    unreachable = AssertionError("A test reached the model provider without standing in for it")
    with (
        patch("sparkth.plugins.compose.conversation_title.generate_conversation_title"),
        patch(GET_PROVIDER, side_effect=unreachable),
    ):
        yield


@pytest.fixture(autouse=True)
def studio_sessions_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_openedx_settings(), "studio_sessions_enabled", True)


@pytest.fixture(autouse=True)
async def finished_turn_tasks() -> AsyncIterator[None]:
    """Wait for the work a turn leaves running after its reply, before the test's database goes.

    A turn records its analytics on tasks of their own. One still writing when the database is torn
    down would fail whichever test runs next.
    """
    yield
    for _round in range(3):
        pending = asyncio.all_tasks() - {asyncio.current_task()}
        if not pending:
            break
        await asyncio.wait(pending, timeout=10)


@pytest.fixture(autouse=True)
async def registered_site(session: AsyncSession) -> None:
    """A registered site whose author 42 signs in as user 1."""
    session.add(get_site(generate_signing_key()))
    await session.commit()
    session.add(OpenEdxIdentity(site_id=SITE_ID, lms_user_id=42, user_id=AUTHOR_ID, lms_username="author1"))
    await session.commit()


async def seed_key(session: AsyncSession, user_id: int, secret: str = "sk-author") -> int:
    """An active AI key held by ``user_id`` whose secret is ``secret``, committed, returning its id."""
    config = LLMConfig(
        user_id=user_id,
        name=f"key-{user_id}",
        provider="openai",
        model="gpt-4o",
        encrypted_key=get_encryption_service(get_settings().ENCRYPTION_KEY).encrypt(secret),
        masked_key="sk-***",
    )
    session.add(config)
    await session.commit()
    await session.refresh(config)
    assert config.id is not None
    return config.id


async def give_site_a_key(session: AsyncSession) -> int:
    """Set an AI key held by a service account as the site's key, returning the key's id."""
    session.add(User(id=SERVICE_USER_ID, name="Site", username="site-service", email="site@example.com"))
    await session.commit()
    config_id = await seed_key(session, SERVICE_USER_ID, "sk-site")
    site = await session.get(OpenEdxSite, SITE_ID)
    assert site is not None
    site.llm_config_id = config_id
    site.service_user_id = SERVICE_USER_ID
    session.add(site)
    await session.commit()
    return config_id


async def open_session(*, with_access: bool = True, **access_overrides: Any) -> dict[str, str]:
    """Cache what an open Studio session of the author holds, and return the headers of its requests."""
    await store_author_token(AUTHOR_TOKEN, AUTHOR_ID, SITE_ID, 3000)
    if with_access:
        access = CourseAccess.model_validate(get_access_body(**access_overrides))
        await store_course_access(access, AUTHOR_ID, SITE_ID)
    return get_headers(SITE_ID)


def get_headers(site_id: str | None) -> dict[str, str]:
    """The headers of a request by the author: of a Studio session of ``site_id``, or of a plain login."""
    claims = {"sub": AUTHOR, STUDIO_SITE_CLAIM: site_id} if site_id is not None else {"sub": AUTHOR}
    return {"Authorization": f"Bearer {create_access_token(claims)}"}


def get_context(**changes: Any) -> dict[str, Any]:
    return {"site_id": SITE_ID, "course_key": COURSE_KEY, "surface": "unit", "block_key": UNIT, **changes}


def get_turn_body(llm_config_id: int | None = None, **changes: Any) -> dict[str, Any]:
    body: dict[str, Any] = {"messages": [{"role": "user", "content": "Add a summary"}], **changes}
    if llm_config_id is not None:
        body["llm_config_id"] = llm_config_id
    return body


def get_turn_answer() -> dict[str, Any]:
    """What a finished turn returns, for a test that stands in for the model."""
    return {"content": "On it.", "metadata": {}, "routing": MagicMock(agent=None, refused=False)}


def get_studio_http(*responses: AsyncMock) -> MagicMock:
    """A session whose requests answer ``responses`` in order."""
    http = MagicMock()
    http.request.side_effect = list(responses)
    http.closed = False
    http.close = AsyncMock()
    return http


async def count_conversations(client: AsyncClient, headers: dict[str, str], **filters: str) -> int:
    """How many conversations the author has, or how many match ``filters``."""
    response = await client.get(CONVERSATIONS_URL, params=filters, headers=headers)
    assert response.status_code == 200, response.text
    return int(response.json()["total"])


def get_stream_events(response: httpx.Response) -> list[dict[str, Any]]:
    """The events of a streamed reply, in order, without its heartbeats."""
    chunks = response.text.split("\n\n")
    return [json.loads(chunk.removeprefix("data: ")) for chunk in chunks if chunk.startswith("data: ")]


def return_model(model: ScriptedChatModel, streaming: bool = False, callbacks: Any = None) -> ScriptedChatModel:
    """Stand in for a provider's model factory with one that always returns ``model``."""
    return model


def get_scripted_provider(
    planner_replies: list[AIMessage],
    agent_replies: list[AIMessage],
    provider_name: str,
    api_key: str,
    model: str,
    **settings: Any,
) -> BaseChatProvider:
    """Stand in for the route's ``get_provider``: the real provider, whose model replies from a script.

    The planner's small model replies with ``planner_replies`` and every other model with ``agent_replies``.
    """
    provider = get_provider(provider_name, api_key, model, **settings)
    replies = planner_replies if model == small_model_for(provider_name) else agent_replies
    scripted = ScriptedChatModel(messages=iter(replies), disable_streaming=True)
    provider._create_llm = partial(return_model, scripted)  # type: ignore[method-assign]
    return provider


class TestAStudioSessionAuthorizesItsTurns:
    async def test_a_turn_in_the_authors_course_runs_and_is_kept_with_its_site_and_course(
        self, client: AsyncClient, session: AsyncSession
    ) -> None:
        headers = await open_session()
        body = get_turn_body(await seed_key(session, AUTHOR_ID), context=get_context())

        with patch(GET_PROVIDER, MagicMock()), patch(COMPLETE_TURN, return_value=get_turn_answer()):
            response = await client.post(CONVERSATIONS_URL, json=body, headers=headers)

        assert response.status_code == 200, response.text
        assert response.json()["change_set"] == []
        assert await count_conversations(client, headers, course_key=COURSE_KEY) == 1
        assert await count_conversations(client, headers, course_key="course-v1:Acme+CHEM200+2027") == 0

    async def test_a_session_whose_author_token_is_gone_has_expired(
        self, client: AsyncClient, session: AsyncSession
    ) -> None:
        body = get_turn_body(await seed_key(session, AUTHOR_ID), context=get_context())

        response = await client.post(CONVERSATIONS_URL, json=body, headers=get_headers(SITE_ID))

        assert response.status_code == 401
        assert response.json() == {"detail": SESSION_EXPIRED}

    async def test_a_plain_login_may_not_send_a_course_context(
        self, client: AsyncClient, session: AsyncSession
    ) -> None:
        body = get_turn_body(await seed_key(session, AUTHOR_ID), context=get_context())

        response = await client.post(CONVERSATIONS_URL, json=body, headers=get_headers(None))

        assert response.status_code == 403
        assert response.json() == {"detail": "A course context can only be sent from Open edX Studio."}

    async def test_a_context_of_another_site_is_refused(self, client: AsyncClient, session: AsyncSession) -> None:
        headers = await open_session()
        body = get_turn_body(await seed_key(session, AUTHOR_ID), context=get_context(site_id="edly-other"))

        response = await client.post(CONVERSATIONS_URL, json=body, headers=headers)

        assert response.status_code == 403
        assert response.json() == {"detail": "This course context belongs to another Open edX site."}

    async def test_a_site_disabled_since_the_session_opened_is_unknown(
        self, client: AsyncClient, session: AsyncSession
    ) -> None:
        headers = await open_session()
        site = await session.get(OpenEdxSite, SITE_ID)
        assert site is not None
        site.enabled = False
        session.add(site)
        await session.commit()

        response = await client.post(CONVERSATIONS_URL, json=get_turn_body(context=get_context()), headers=headers)

        assert response.status_code == 404
        assert response.json() == {"detail": "Unknown Open edX site"}

    async def test_a_session_opened_before_studio_sessions_were_switched_off_runs_no_turn(
        self, client: AsyncClient, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        headers = await open_session()
        body = get_turn_body(await seed_key(session, AUTHOR_ID), context=get_context())
        monkeypatch.setattr(get_openedx_settings(), "studio_sessions_enabled", False)

        with patch(GET_PROVIDER, MagicMock()), patch(COMPLETE_TURN, return_value=get_turn_answer()):
            response = await client.post(CONVERSATIONS_URL, json=body, headers=headers)

        assert response.status_code == 404
        assert response.json() == {"detail": "Studio sessions are switched off"}

    async def test_a_course_whose_cached_answer_expired_is_checked_with_studio_again(
        self, client: AsyncClient, session: AsyncSession
    ) -> None:
        headers = await open_session(with_access=False)
        body = get_turn_body(await seed_key(session, AUTHOR_ID), context=get_context())
        http = get_studio_http(http_response(200, json.dumps(get_access_body())))

        with (
            patch("sparkth.lib.http.ClientSession", return_value=http),
            patch(GET_PROVIDER, MagicMock()),
            patch(COMPLETE_TURN, return_value=get_turn_answer()),
        ):
            response = await client.post(CONVERSATIONS_URL, json=body, headers=headers)

        assert response.status_code == 200, response.text
        assert str(http.request.call_args.args[1]) == f"{STUDIO}/api/sparkth/v1/courses/{COURSE_KEY}/access"
        assert http.request.call_args.kwargs["headers"]["Authorization"] == f"Jwt {AUTHOR_TOKEN}"

    @pytest.mark.parametrize(
        ("studio_status", "overrides", "status", "detail"),
        [
            (403, {}, 403, "You need edit access to this course"),
            (200, {"can_write": False}, 403, "You need edit access to this course"),
            (200, {"enabled": False}, 409, "Compose is switched off for this course"),
            (500, {}, 502, "Studio could not confirm your access to this course"),
        ],
        ids=["access-lost", "read-only", "compose-off", "studio-down"],
    )
    async def test_an_author_who_may_no_longer_use_compose_in_the_course_is_refused(
        self,
        client: AsyncClient,
        session: AsyncSession,
        studio_status: int,
        overrides: dict[str, Any],
        status: int,
        detail: str,
    ) -> None:
        headers = await open_session(with_access=False)
        body = get_turn_body(await seed_key(session, AUTHOR_ID), context=get_context())
        http = get_studio_http(http_response(studio_status, json.dumps(get_access_body(**overrides))))

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            response = await client.post(CONVERSATIONS_URL, json=body, headers=headers)

        assert response.status_code == status
        assert response.json() == {"detail": detail}
        assert await count_conversations(client, headers) == 0


class TestTheSitesKeyAndSettings:
    async def test_a_turn_without_a_key_runs_on_the_sites_key(self, client: AsyncClient, session: AsyncSession) -> None:
        headers = await open_session()
        await give_site_a_key(session)
        await seed_key(session, AUTHOR_ID)
        get_provider_stub = MagicMock()

        with patch(GET_PROVIDER, get_provider_stub), patch(COMPLETE_TURN, return_value=get_turn_answer()):
            response = await client.post(CONVERSATIONS_URL, json=get_turn_body(context=get_context()), headers=headers)

        assert response.status_code == 200, response.text
        keys = {call.kwargs.get("api_key") or call.args[1] for call in get_provider_stub.call_args_list}
        assert keys == {"sk-site"}
        assert await count_conversations(client, headers) == 1

    async def test_a_site_without_a_key_cannot_run_a_turn_that_names_none(self, client: AsyncClient) -> None:
        headers = await open_session()

        response = await client.post(CONVERSATIONS_URL, json=get_turn_body(context=get_context()), headers=headers)

        assert response.status_code == 503
        assert "Ask your site administrator" in response.json()["detail"]

    async def test_a_plain_login_never_runs_on_a_sites_key(self, client: AsyncClient, session: AsyncSession) -> None:
        await give_site_a_key(session)

        response = await client.post(CONVERSATIONS_URL, json=get_turn_body(), headers=get_headers(None))

        assert response.status_code == 422
        assert response.json()["detail"][0]["loc"] == ["body", "llm_config_id"]

    async def test_a_course_that_switched_documents_off_refuses_attachments(
        self, client: AsyncClient, session: AsyncSession
    ) -> None:
        headers = await open_session(settings={"allow_documents": False})
        body = get_turn_body(await seed_key(session, AUTHOR_ID), context=get_context(), document_ids=[3])

        response = await client.post(CONVERSATIONS_URL, json=body, headers=headers)

        assert response.status_code == 403
        assert response.json()["detail"].startswith("Documents are switched off for this course.")


class TestAStreamedTurnWritesToTheOpenUnit:
    """The whole path: a real planner and agent, the Open edX tool, Studio, and the stream the author reads."""

    async def run_turn(
        self, client: AsyncClient, session: AsyncSession, tool_call: dict[str, Any], http: MagicMock, **context: Any
    ) -> Any:
        headers = await open_session()
        body = get_turn_body(await seed_key(session, AUTHOR_ID), context=get_context(**context), stream=True)
        hand_off = {"name": OPENEDX_AGENT.name, "args": {"request": "Add a summary."}, "id": "hand_off"}
        planner_replies = [AIMessage("", tool_calls=[hand_off]), AIMessage("")]
        agent_replies = [AIMessage("", tool_calls=[tool_call]), AIMessage("Done.")]

        with (
            patch("sparkth.lib.http.ClientSession", return_value=http),
            patch(GET_PROVIDER, partial(get_scripted_provider, planner_replies, agent_replies)),
        ):
            return await client.post(CONVERSATIONS_URL, json=body, headers=headers)

    async def test_a_component_created_in_the_open_unit_is_sent_and_stored_as_the_turns_change_set(
        self, client: AsyncClient, session: AsyncSession
    ) -> None:
        arguments = {"course_id": COURSE_KEY, "parent_locator": UNIT, "category": "html", "display_name": "Summary"}
        tool_call = {"name": "openedx_create_xblock", "args": arguments, "id": "create"}
        http = get_studio_http(http_response(200, json.dumps({"locator": NEW_HTML})))

        response = await self.run_turn(client, session, tool_call, http)

        events = get_stream_events(response)
        created = {
            "action": "created",
            "locator": NEW_HTML,
            "block_type": "html",
            "display_name": "Summary",
            "parent_locator": UNIT,
            "course_key": COURSE_KEY,
        }
        assert {
            "done": False,
            "status": "tool_call",
            "tool_name": "openedx_create_xblock",
            "tool_status": "done",
        } in events
        assert events[-2] == {"done": False, "status": "change_set", "changes": [created]}
        assert events[-1]["done"] is True
        assert http.request.call_args.kwargs["headers"]["Authorization"] == f"Jwt {AUTHOR_TOKEN}"
        reloaded = await client.get(
            f"{CONVERSATIONS_URL}/{events[-1]['conversation_id']}", headers=get_headers(SITE_ID)
        )
        assert reloaded.json()["messages"][-1]["change_set"] == [created]

    async def test_a_section_created_from_the_outline_page_is_sent_as_the_turns_change_set(
        self, client: AsyncClient, session: AsyncSession
    ) -> None:
        course_block = "block-v1:Acme+BIO101+2027+type@course+block@course"
        section = "block-v1:Acme+BIO101+2027+type@chapter+block@s1"
        arguments = {
            "course_id": COURSE_KEY,
            "parent_locator": course_block,
            "category": "chapter",
            "display_name": "Week 3",
        }
        tool_call = {"name": "openedx_create_xblock", "args": arguments, "id": "create"}
        http = get_studio_http(http_response(200, json.dumps({"locator": section})))

        response = await self.run_turn(client, session, tool_call, http, surface="outline", block_key=None)

        [change] = get_stream_events(response)[-2]["changes"]
        assert (change["action"], change["block_type"], change["locator"]) == ("created", "chapter", section)
        assert (change["display_name"], change["parent_locator"]) == ("Week 3", course_block)

    async def test_a_write_outside_the_open_unit_fails_and_changes_nothing(
        self, client: AsyncClient, session: AsyncSession
    ) -> None:
        arguments = {"course_id": COURSE_KEY, "parent_locator": UNIT, "category": "vertical", "display_name": "Unit 2"}
        tool_call = {"name": "openedx_create_xblock", "args": arguments, "id": "create"}
        http = get_studio_http()

        response = await self.run_turn(client, session, tool_call, http)

        events = get_stream_events(response)
        assert {
            "done": False,
            "status": "tool_call",
            "tool_name": "openedx_create_xblock",
            "tool_status": "failed",
        } in events
        assert events[-2] == {"done": False, "status": "change_set", "changes": []}
        assert http.request.call_count == 0
