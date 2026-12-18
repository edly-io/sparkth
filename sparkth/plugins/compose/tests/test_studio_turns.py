"""Tests for turns sent from Open edX Studio: their context, their AI key and their change set."""

import gc
import json
from collections.abc import AsyncGenerator, Iterator
from functools import partial
from typing import Any
from unittest.mock import MagicMock, patch

import httpx
import pytest
from httpx import AsyncClient
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.documents import Document, DocumentStatus
from sparkth.lib.encryption import get_encryption_service
from sparkth.lib.models import LLMConfig, User
from sparkth.lib.plugins import SparkthPlugin
from sparkth.lib.settings import get_settings
from sparkth.plugins.compose.lib.enums import ChangeAction
from sparkth.plugins.compose.lib.studio import (
    STUDIO_SESSION_PROVIDERS,
    BlockChange,
    SiteAIKey,
    StudioSessionProvider,
    StudioTurnContext,
    StudioTurnGrant,
    get_studio_turn_or_none,
)
from sparkth.plugins.compose.models import Conversation
from sparkth.plugins.compose.planner import PlannerSetup, TurnRouting
from sparkth.plugins.compose.tests.helpers import (
    START_CONVERSATION_URL,
    STREAM_TURN,
    answering_model,
    build_conversation_turn_url,
    planning,
    refusal,
    seed_llm_config,
    stored_messages,
)

SITE_ID = "edly-acme"
COURSE_KEY = "course-v1:Acme+BIO101+2027"
OTHER_COURSE_KEY = "course-v1:Acme+CHEM200+2027"
UNIT = "block-v1:Acme+BIO101+2027+type@vertical+block@unit1"
NEW_HTML = "block-v1:Acme+BIO101+2027+type@html+block@new"
SERVICE_USER_ID = 7
GET_PROVIDER = "sparkth.plugins.compose.routes.utils.turn.get_provider"
COMPLETE_TURN = "sparkth.plugins.compose.routes.utils.turn.complete_turn"

CREATED_HTML = BlockChange(
    action=ChangeAction.CREATED,
    locator=NEW_HTML,
    block_type="html",
    display_name="Net ATP yield",
    parent_locator=UNIT,
    course_key=COURSE_KEY,
)
# What a tool keeps about a change for itself: stored with the reply, never sent.
SNAPSHOT = {"before": {"display_name": "kept server-side"}}

CREATED_HTML_JSON = {
    "action": "created",
    "locator": NEW_HTML,
    "block_type": "html",
    "display_name": "Net ATP yield",
    "parent_locator": UNIT,
    "course_key": COURSE_KEY,
    "undone": False,
    "changed_fields": None,
}

pytestmark = pytest.mark.usefixtures("current_user", "fake_redis")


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


class FakeStudioSession:
    """A Studio session provider standing in for the plugin that opens Studio sessions.

    Attributes:
        site_id: The site the request's session belongs to, or ``None`` when it is not a Studio session.
        ai_key: The site's AI key the session grants.
        allows_documents: Whether the session lets a turn attach documents.
        authorized: The site, context and user of each turn the session was asked about.
    """

    def __init__(self) -> None:
        self.site_id: str | None = SITE_ID
        self.ai_key: SiteAIKey | None = None
        self.allows_documents = True
        self.authorized: list[tuple[str, StudioTurnContext | None, int]] = []

    def get_site_id(self) -> str | None:
        return self.site_id

    async def authorize_turn(
        self, site_id: str, context: StudioTurnContext | None, user_id: int, session: AsyncSession
    ) -> StudioTurnGrant:
        self.authorized.append((site_id, context, user_id))
        return StudioTurnGrant(site_id, self.ai_key, self.allows_documents)


@pytest.fixture
def studio_session() -> Iterator[FakeStudioSession]:
    """Make every request a Studio session of the site ``edly-acme``, until the test ends."""
    plugin = SparkthPlugin("stub-studio")
    fake = FakeStudioSession()
    STUDIO_SESSION_PROVIDERS.add_item(plugin, StudioSessionProvider(fake.get_site_id, fake.authorize_turn))
    yield fake
    del plugin
    gc.collect()


@pytest.fixture
async def llm_config_id(session: AsyncSession) -> int:
    """An AI key of the caller, user 1."""
    return await seed_llm_config(session, 1)


async def seed_site_key(session: AsyncSession, **changes: Any) -> SiteAIKey:
    """An AI key held by the site's service account, committed."""
    session.add(User(id=SERVICE_USER_ID, name="Site", username="site-service", email="site@example.com"))
    fields: dict[str, Any] = {
        "user_id": SERVICE_USER_ID,
        "name": "site-key",
        "provider": "openai",
        "model": "gpt-4o",
        "encrypted_key": get_encryption_service(get_settings().ENCRYPTION_KEY).encrypt("sk-site"),
        "masked_key": "sk-***",
        **changes,
    }
    config = LLMConfig(**fields)
    session.add(config)
    await session.commit()
    await session.refresh(config)
    assert config.id is not None
    return SiteAIKey(config.id, SERVICE_USER_ID)


def get_context(**changes: Any) -> dict[str, Any]:
    return {"site_id": SITE_ID, "course_key": COURSE_KEY, "surface": "unit", "block_key": UNIT, **changes}


def get_turn_body(llm_config_id: int | None = None, **changes: Any) -> dict[str, Any]:
    body: dict[str, Any] = {"messages": [{"role": "user", "content": "Add a summary"}], **changes}
    if llm_config_id is not None:
        body["llm_config_id"] = llm_config_id
    return body


def get_provider_stub() -> MagicMock:
    """A provider whose model answers every call, as the route's ``get_provider`` returns it."""
    provider = MagicMock()
    provider.create_llm.return_value = answering_model("On it.")
    return MagicMock(return_value=provider)


def get_turn_answer() -> dict[str, Any]:
    """What a finished turn returns, for a test that stands in for the model."""
    return {"content": "On it.", "metadata": {}, "routing": TurnRouting()}


async def answer_after_writing(
    changes: list[BlockChange], messages: list[dict[str, Any]], provider: Any, max_tool_executions: int, **planner: Any
) -> dict[str, Any]:
    """Stand in for ``complete_turn`` with a turn whose tools wrote ``changes`` to the course."""
    studio_turn = get_studio_turn_or_none()
    assert studio_turn is not None
    studio_turn.changes.extend(changes)
    studio_turn.snapshots.update({change.locator: SNAPSHOT for change in changes})
    return get_turn_answer()


async def stream_after_writing(
    changes: list[BlockChange],
    failure: Exception | None,
    messages: list[dict[str, Any]],
    provider: Any,
    max_tool_executions: int,
    *,
    planner_setup: PlannerSetup,
) -> AsyncGenerator[dict[str, Any], None]:
    """Stand in for ``stream_turn`` with a turn whose tool writes ``changes``, then answers or fails."""
    yield {"type": "tool_start", "name": "openedx_create_xblock"}
    studio_turn = get_studio_turn_or_none()
    if studio_turn is not None:
        studio_turn.changes.extend(changes)
    yield {"type": "tool_end", "name": "openedx_create_xblock", "failure": None}
    if failure is not None:
        raise failure
    yield {"type": "token", "content": "Added."}


def get_stream_events(response: httpx.Response) -> list[dict[str, Any]]:
    """The events of a streamed reply, in order, without its heartbeats."""
    chunks = response.text.split("\n\n")
    return [json.loads(chunk.removeprefix("data: ")) for chunk in chunks if chunk.startswith("data: ")]


async def get_conversation(session: AsyncSession, conversation_uuid: str) -> Conversation:
    result = await session.exec(select(Conversation))
    return next(conversation for conversation in result.all() if str(conversation.uuid) == conversation_uuid)


class TestAContextIsOnlyTakenFromItsOwnStudioSession:
    async def test_a_request_that_is_not_a_studio_session_may_not_send_a_context(
        self, client: AsyncClient, llm_config_id: int
    ) -> None:
        response = await client.post(START_CONVERSATION_URL, json=get_turn_body(llm_config_id, context=get_context()))

        assert response.status_code == 403
        assert response.json() == {"detail": "A course context can only be sent from Open edX Studio."}

    async def test_a_context_of_another_site_than_the_sessions_is_refused(
        self, client: AsyncClient, llm_config_id: int, studio_session: FakeStudioSession
    ) -> None:
        body = get_turn_body(llm_config_id, context=get_context(site_id="edly-other"))

        response = await client.post(START_CONVERSATION_URL, json=body)

        assert response.status_code == 403
        assert response.json() == {"detail": "This course context belongs to another Open edX site."}
        assert studio_session.authorized == []

    async def test_the_session_is_asked_about_the_turns_course(
        self, client: AsyncClient, llm_config_id: int, studio_session: FakeStudioSession
    ) -> None:
        with patch(GET_PROVIDER, get_provider_stub()), patch(COMPLETE_TURN, return_value=get_turn_answer()):
            response = await client.post(
                START_CONVERSATION_URL, json=get_turn_body(llm_config_id, context=get_context())
            )

        assert response.status_code == 200, response.text
        [(site_id, context, user_id)] = studio_session.authorized
        assert (site_id, user_id) == (SITE_ID, 1)
        assert context is not None and context.course_key == COURSE_KEY

    @pytest.mark.parametrize(
        "context",
        [get_context(course_key="BIO101"), get_context(block_key="unit1"), get_context(surface="library")],
        ids=["course-key", "block-key", "surface"],
    )
    async def test_a_malformed_context_is_rejected_before_the_session_is_asked(
        self, client: AsyncClient, llm_config_id: int, studio_session: FakeStudioSession, context: dict[str, Any]
    ) -> None:
        response = await client.post(START_CONVERSATION_URL, json=get_turn_body(llm_config_id, context=context))

        assert response.status_code == 422
        assert response.json()["detail"][0]["loc"][:2] == ["body", "context"]
        assert studio_session.authorized == []


class TestTheSitesAIKey:
    async def test_a_studio_turn_without_a_key_runs_on_the_sites_key(
        self, client: AsyncClient, session: AsyncSession, studio_session: FakeStudioSession
    ) -> None:
        studio_session.ai_key = await seed_site_key(session)
        get_provider = get_provider_stub()

        with patch(GET_PROVIDER, get_provider), patch(COMPLETE_TURN, return_value=get_turn_answer()):
            response = await client.post(START_CONVERSATION_URL, json=get_turn_body(context=get_context()))

        assert response.status_code == 200, response.text
        keys = {call.kwargs.get("api_key") or call.args[1] for call in get_provider.call_args_list}
        assert keys == {"sk-site"}
        conversation = await get_conversation(session, response.json()["conversation_id"])
        assert conversation.llm_config_id == studio_session.ai_key.config_id
        assert conversation.user_id == 1

    async def test_the_sites_key_also_runs_a_studio_turn_that_names_no_course(
        self, client: AsyncClient, session: AsyncSession, studio_session: FakeStudioSession
    ) -> None:
        studio_session.ai_key = await seed_site_key(session)

        with patch(GET_PROVIDER, get_provider_stub()), patch(COMPLETE_TURN, return_value=get_turn_answer()):
            response = await client.post(START_CONVERSATION_URL, json=get_turn_body())

        assert response.status_code == 200, response.text
        assert studio_session.authorized == [(SITE_ID, None, 1)]
        conversation = await get_conversation(session, response.json()["conversation_id"])
        assert (conversation.studio_site_id, conversation.studio_course_key) == (SITE_ID, None)

    async def test_a_site_without_a_key_tells_the_author_who_can_fix_it(
        self, client: AsyncClient, studio_session: FakeStudioSession
    ) -> None:
        response = await client.post(START_CONVERSATION_URL, json=get_turn_body(context=get_context()))

        assert response.status_code == 503
        assert response.json() == {
            "detail": (
                "Compose has no AI key set up for this Open edX site. Ask your site administrator to set one up."
            )
        }

    @pytest.mark.parametrize("changes", [{"is_active": False}, {"model": ""}], ids=["deactivated", "no-model"])
    async def test_a_site_key_that_cannot_be_used_is_reported_the_same_way(
        self, client: AsyncClient, session: AsyncSession, studio_session: FakeStudioSession, changes: dict[str, Any]
    ) -> None:
        studio_session.ai_key = await seed_site_key(session, **changes)

        response = await client.post(START_CONVERSATION_URL, json=get_turn_body(context=get_context()))

        assert response.status_code == 503
        assert "Ask your site administrator" in response.json()["detail"]

    async def test_an_author_cannot_choose_the_model_the_site_pays_for(
        self, client: AsyncClient, session: AsyncSession, studio_session: FakeStudioSession
    ) -> None:
        studio_session.ai_key = await seed_site_key(session)
        body = get_turn_body(context=get_context(), model_override="gpt-4o-mini")

        response = await client.post(START_CONVERSATION_URL, json=body)

        assert response.status_code == 403
        assert response.json() == {"detail": "The model cannot be chosen for a turn that runs on the site's AI key."}
        assert (await session.exec(select(Conversation))).all() == []

    async def test_an_author_still_chooses_the_model_of_their_own_key(
        self, client: AsyncClient, llm_config_id: int, studio_session: FakeStudioSession
    ) -> None:
        get_provider = get_provider_stub()
        body = get_turn_body(llm_config_id, context=get_context(), model_override="gpt-4o-mini")

        with patch(GET_PROVIDER, get_provider), patch(COMPLETE_TURN, return_value=get_turn_answer()):
            response = await client.post(START_CONVERSATION_URL, json=body)

        assert response.status_code == 200, response.text
        assert response.json()["model"] == "gpt-4o-mini"

    async def test_a_turn_outside_studio_still_needs_a_key(self, client: AsyncClient) -> None:
        response = await client.post(START_CONVERSATION_URL, json=get_turn_body())

        assert response.status_code == 422
        [error] = response.json()["detail"]
        assert (error["type"], error["loc"], error["msg"]) == ("missing", ["body", "llm_config_id"], "Field required")

    async def test_a_studio_turn_that_names_a_key_follows_the_callers_own_key_rules(
        self, client: AsyncClient, session: AsyncSession, studio_session: FakeStudioSession
    ) -> None:
        studio_session.ai_key = await seed_site_key(session)

        response = await client.post(
            START_CONVERSATION_URL, json=get_turn_body(studio_session.ai_key.config_id, context=get_context())
        )

        assert response.status_code == 404
        assert "No AI Key found for the current user" in response.json()["detail"]


class TestDocumentsFollowTheCoursesSetting:
    @pytest.mark.parametrize(
        "attached",
        [
            {"document_ids": [10]},
            {"files": [{"name": "notes.txt", "text": "Cells", "size": 5}]},
            {
                "messages": [
                    {
                        "role": "user",
                        "content": [{"type": "text", "text": "Use this"}, {"type": "drive_file", "file_id": 10}],
                    }
                ]
            },
        ],
        ids=["document-ids", "uploaded-files", "content-blocks"],
    )
    async def test_a_course_that_switched_documents_off_refuses_a_turn_that_attaches_any(
        self,
        client: AsyncClient,
        session: AsyncSession,
        llm_config_id: int,
        studio_session: FakeStudioSession,
        attached: dict[str, Any],
    ) -> None:
        studio_session.allows_documents = False
        session.add(Document(id=10, user_id=1, name="Biology.pdf", status=DocumentStatus.READY))
        await session.commit()

        response = await client.post(
            START_CONVERSATION_URL, json=get_turn_body(llm_config_id, context=get_context(), **attached)
        )

        assert response.status_code == 403
        assert response.json() == {
            "detail": "Documents are switched off for this course. Remove the attachments and send your message again."
        }
        assert (await session.exec(select(Conversation))).all() == []

    @pytest.mark.parametrize(
        "attached",
        [{"document_ids": [10]}, {"files": [{"name": "notes.txt", "text": "Cells", "size": 5}]}],
        ids=["document-ids", "uploaded-files"],
    )
    async def test_a_studio_turn_that_names_no_course_takes_no_attachment(
        self,
        client: AsyncClient,
        session: AsyncSession,
        llm_config_id: int,
        studio_session: FakeStudioSession,
        attached: dict[str, Any],
    ) -> None:
        response = await client.post(START_CONVERSATION_URL, json=get_turn_body(llm_config_id, **attached))

        assert response.status_code == 403
        assert response.json() == {
            "detail": "Attachments need a course. Send your message from a course page in Studio."
        }
        assert (await session.exec(select(Conversation))).all() == []

    async def test_a_turn_without_attachments_runs_in_a_course_that_switched_documents_off(
        self, client: AsyncClient, llm_config_id: int, studio_session: FakeStudioSession
    ) -> None:
        studio_session.allows_documents = False

        with patch(GET_PROVIDER, get_provider_stub()), patch(COMPLETE_TURN, return_value=get_turn_answer()):
            response = await client.post(
                START_CONVERSATION_URL, json=get_turn_body(llm_config_id, context=get_context())
            )

        assert response.status_code == 200, response.text


class TestAConversationRemembersWhereItIsHeld:
    async def start_conversation(self, client: AsyncClient, llm_config_id: int, **context: Any) -> str:
        with patch(GET_PROVIDER, get_provider_stub()), patch(COMPLETE_TURN, return_value=get_turn_answer()):
            response = await client.post(
                START_CONVERSATION_URL, json=get_turn_body(llm_config_id, context=get_context(**context))
            )
        assert response.status_code == 200, response.text
        return str(response.json()["conversation_id"])

    async def test_a_new_conversation_keeps_its_site_course_and_page(
        self, client: AsyncClient, session: AsyncSession, llm_config_id: int, studio_session: FakeStudioSession
    ) -> None:
        conversation_uuid = await self.start_conversation(client, llm_config_id, selected_block_keys=[NEW_HTML])

        conversation = await get_conversation(session, conversation_uuid)
        assert (conversation.studio_site_id, conversation.studio_course_key) == (SITE_ID, COURSE_KEY)
        assert conversation.studio_context == {
            "surface": "unit",
            "block_key": UNIT,
            "selected_block_keys": [NEW_HTML],
        }

    async def test_a_later_turn_moves_the_conversation_to_its_page(
        self, client: AsyncClient, session: AsyncSession, llm_config_id: int, studio_session: FakeStudioSession
    ) -> None:
        conversation_uuid = await self.start_conversation(client, llm_config_id)
        body = get_turn_body(llm_config_id, context=get_context(surface="outline", block_key=None))

        with patch(GET_PROVIDER, get_provider_stub()), patch(COMPLETE_TURN, return_value=get_turn_answer()):
            response = await client.post(build_conversation_turn_url(conversation_uuid), json=body)

        assert response.status_code == 200, response.text
        conversation = await get_conversation(session, conversation_uuid)
        await session.refresh(conversation)
        assert conversation.studio_course_key == COURSE_KEY
        assert conversation.studio_context == {"surface": "outline", "block_key": None, "selected_block_keys": []}

    async def test_a_conversation_about_one_course_takes_no_turn_about_another(
        self, client: AsyncClient, session: AsyncSession, llm_config_id: int, studio_session: FakeStudioSession
    ) -> None:
        conversation_uuid = await self.start_conversation(client, llm_config_id)
        body = get_turn_body(llm_config_id, context=get_context(course_key=OTHER_COURSE_KEY, block_key=None))

        response = await client.post(build_conversation_turn_url(conversation_uuid), json=body)

        assert response.status_code == 403
        assert response.json() == {
            "detail": "This conversation is about another course. Start a new conversation for this course."
        }
        assert len(await stored_messages(session, conversation_uuid)) == 2

    async def test_a_conversation_of_one_site_takes_no_turn_from_another(
        self, client: AsyncClient, session: AsyncSession, llm_config_id: int, studio_session: FakeStudioSession
    ) -> None:
        conversation_uuid = await self.start_conversation(client, llm_config_id)
        studio_session.site_id = "edly-other"

        response = await client.post(build_conversation_turn_url(conversation_uuid), json=get_turn_body(llm_config_id))

        assert response.status_code == 403
        assert response.json() == {"detail": "This conversation belongs to another Open edX site."}

    async def test_the_list_is_filtered_by_course_within_the_sessions_site(
        self, client: AsyncClient, session: AsyncSession, llm_config_id: int, studio_session: FakeStudioSession
    ) -> None:
        in_course = await self.start_conversation(client, llm_config_id)
        await self.start_conversation(client, llm_config_id, course_key=OTHER_COURSE_KEY, block_key=None)
        session.add(
            Conversation(
                user_id=1, provider="openai", model="gpt-4o", studio_site_id="edly-other", studio_course_key=COURSE_KEY
            )
        )
        session.add(Conversation(user_id=1, provider="openai", model="gpt-4o"))
        await session.commit()

        filtered = await client.get(START_CONVERSATION_URL, params={"course_key": COURSE_KEY})
        everything = await client.get(START_CONVERSATION_URL)

        assert filtered.status_code == 200, filtered.text
        assert [conversation["id"] for conversation in filtered.json()["conversations"]] == [in_course]
        assert filtered.json()["total"] == 1
        assert everything.json()["total"] == 4

    async def test_outside_studio_the_course_filter_reads_every_site(
        self, client: AsyncClient, session: AsyncSession
    ) -> None:
        for site_id in (SITE_ID, "edly-other"):
            session.add(
                Conversation(
                    user_id=1, provider="openai", model="gpt-4o", studio_site_id=site_id, studio_course_key=COURSE_KEY
                )
            )
        session.add(Conversation(user_id=1, provider="openai", model="gpt-4o"))
        await session.commit()

        response = await client.get(START_CONVERSATION_URL, params={"course_key": COURSE_KEY})

        assert response.json()["total"] == 2

    async def test_a_course_filter_that_is_not_a_course_key_is_rejected(self, client: AsyncClient) -> None:
        response = await client.get(START_CONVERSATION_URL, params={"course_key": "BIO101"})

        assert response.status_code == 422


class TestTheChangeSet:
    async def test_a_streamed_turn_sends_its_changes_last_before_the_final_event_and_stores_them(
        self,
        client: AsyncClient,
        session: AsyncSession,
        llm_config_id: int,
        studio_session: FakeStudioSession,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(STREAM_TURN, partial(stream_after_writing, [CREATED_HTML], None))
        body = get_turn_body(llm_config_id, context=get_context(), stream=True)

        with patch(GET_PROVIDER, planning(MagicMock(), refusal())):
            response = await client.post(START_CONVERSATION_URL, json=body)

        events = get_stream_events(response)
        assert events[-2] == {"done": False, "status": "change_set", "changes": [CREATED_HTML_JSON]}
        assert events[-1]["done"] is True
        assert events[-1]["message"]["change_set"] == [CREATED_HTML_JSON]
        conversation_uuid = events[-1]["conversation_id"]
        reply = (await stored_messages(session, conversation_uuid))[-1]
        assert reply.change_set == [CREATED_HTML_JSON]

        reloaded = await client.get(f"{START_CONVERSATION_URL}/{conversation_uuid}")
        assert [message["change_set"] for message in reloaded.json()["messages"]] == [None, [CREATED_HTML_JSON]]

    async def test_a_studio_turn_that_changed_nothing_sends_an_empty_change_set(
        self,
        client: AsyncClient,
        llm_config_id: int,
        studio_session: FakeStudioSession,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(STREAM_TURN, partial(stream_after_writing, [], None))
        body = get_turn_body(llm_config_id, context=get_context(), stream=True)

        with patch(GET_PROVIDER, planning(MagicMock(), refusal())):
            response = await client.post(START_CONVERSATION_URL, json=body)

        events = get_stream_events(response)
        assert events[-2] == {"done": False, "status": "change_set", "changes": []}
        assert events[-1]["message"]["change_set"] == []

    async def test_a_turn_without_a_context_sends_and_stores_no_change_set(
        self, client: AsyncClient, session: AsyncSession, llm_config_id: int, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(STREAM_TURN, partial(stream_after_writing, [CREATED_HTML], None))

        with patch(GET_PROVIDER, planning(MagicMock(), refusal())):
            response = await client.post(START_CONVERSATION_URL, json=get_turn_body(llm_config_id, stream=True))

        events = get_stream_events(response)
        assert all(event.get("status") != "change_set" for event in events)
        assert events[-1]["message"]["change_set"] is None
        assert (await stored_messages(session, events[-1]["conversation_id"]))[-1].change_set is None

    async def test_a_turn_that_fails_after_writing_still_sends_and_stores_what_it_wrote(
        self,
        client: AsyncClient,
        session: AsyncSession,
        llm_config_id: int,
        studio_session: FakeStudioSession,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        failure = httpx.RemoteProtocolError("connection reset by peer")
        monkeypatch.setattr(STREAM_TURN, partial(stream_after_writing, [CREATED_HTML], failure))
        body = get_turn_body(llm_config_id, context=get_context(), stream=True)

        with patch(GET_PROVIDER, planning(MagicMock(), refusal())):
            response = await client.post(START_CONVERSATION_URL, json=body)

        events = get_stream_events(response)
        assert events[-2] == {"done": False, "status": "change_set", "changes": [CREATED_HTML_JSON]}
        [conversation] = (await session.exec(select(Conversation))).all()
        error_message = (await stored_messages(session, str(conversation.uuid)))[-1]
        assert events[-1] == {
            "error": "The connection was interrupted. Please try again.",
            "done": True,
            "conversation_id": str(conversation.uuid),
            "message_id": error_message.id,
        }
        assert error_message.is_error is True
        assert error_message.change_set == [CREATED_HTML_JSON]

    async def test_a_turn_that_is_not_streamed_returns_and_stores_its_changes(
        self, client: AsyncClient, session: AsyncSession, llm_config_id: int, studio_session: FakeStudioSession
    ) -> None:
        body = get_turn_body(llm_config_id, context=get_context())

        with (
            patch(GET_PROVIDER, get_provider_stub()),
            patch(COMPLETE_TURN, partial(answer_after_writing, [CREATED_HTML])),
        ):
            response = await client.post(START_CONVERSATION_URL, json=body)

        assert response.status_code == 200, response.text
        assert response.json()["change_set"] == [CREATED_HTML_JSON]
        reply = (await stored_messages(session, response.json()["conversation_id"]))[-1]
        assert reply.change_set == [CREATED_HTML_JSON]
        assert reply.change_snapshots == {CREATED_HTML.locator: SNAPSHOT}
        assert "kept server-side" not in response.text
        reloaded = await client.get(f"{START_CONVERSATION_URL}/{response.json()['conversation_id']}")
        assert "kept server-side" not in reloaded.text

    async def test_a_turn_that_is_not_streamed_and_names_no_course_returns_no_change_set(
        self, client: AsyncClient, llm_config_id: int
    ) -> None:
        with patch(GET_PROVIDER, get_provider_stub()), patch(COMPLETE_TURN, return_value=get_turn_answer()):
            response = await client.post(START_CONVERSATION_URL, json=get_turn_body(llm_config_id))

        assert response.json()["change_set"] is None

    async def test_a_turn_that_is_not_streamed_stores_what_it_wrote_whatever_fails_it(
        self, client: AsyncClient, session: AsyncSession, llm_config_id: int, studio_session: FakeStudioSession
    ) -> None:
        body = get_turn_body(llm_config_id, context=get_context())
        failing = partial(fail_after_writing, UnplannedFailure("boom"))

        with patch(GET_PROVIDER, get_provider_stub()), patch(COMPLETE_TURN, failing):
            with pytest.raises(UnplannedFailure):
                await client.post(START_CONVERSATION_URL, json=body)

        [conversation] = (await session.exec(select(Conversation))).all()
        error_message = (await stored_messages(session, str(conversation.uuid)))[-1]
        assert (error_message.is_error, error_message.change_set) == (True, [CREATED_HTML_JSON])
        assert error_message.content == "The reply could not be generated. Please try again."

    @pytest.mark.parametrize(
        ("failure", "status"),
        [(httpx.RemoteProtocolError("connection reset by peer"), 502), (RuntimeError("boom"), 500)],
        ids=["provider-failure", "unexpected-failure"],
    )
    async def test_a_turn_that_is_not_streamed_and_fails_after_writing_stores_what_it_wrote(
        self,
        client: AsyncClient,
        session: AsyncSession,
        llm_config_id: int,
        studio_session: FakeStudioSession,
        failure: Exception,
        status: int,
    ) -> None:
        body = get_turn_body(llm_config_id, context=get_context())

        with patch(GET_PROVIDER, get_provider_stub()), patch(COMPLETE_TURN, partial(fail_after_writing, failure)):
            response = await client.post(START_CONVERSATION_URL, json=body)

        assert response.status_code == status
        [conversation] = (await session.exec(select(Conversation))).all()
        error_message = (await stored_messages(session, str(conversation.uuid)))[-1]
        assert error_message.is_error is True
        assert error_message.content == response.json()["detail"]
        assert error_message.change_set == [CREATED_HTML_JSON]


class UnplannedFailure(Exception):
    """A failure of a kind the turn route does not expect."""


async def fail_after_writing(
    failure: Exception, messages: list[dict[str, Any]], provider: Any, max_tool_executions: int, **planner: Any
) -> dict[str, Any]:
    """Stand in for ``complete_turn`` with a turn that fails once its tools have written to the course."""
    studio_turn = get_studio_turn_or_none()
    assert studio_turn is not None
    studio_turn.changes.append(CREATED_HTML)
    raise failure


class TestTheModelsAreToldWhereTheAuthorIs:
    async def test_the_planner_and_its_agents_read_the_course_the_page_and_the_rules(
        self, client: AsyncClient, llm_config_id: int, studio_session: FakeStudioSession
    ) -> None:
        body = get_turn_body(llm_config_id, context=get_context(selected_block_keys=[NEW_HTML]))
        captured: list[PlannerSetup] = []

        with patch(GET_PROVIDER, get_provider_stub()), patch(COMPLETE_TURN, partial(capture_planner_setup, captured)):
            response = await client.post(START_CONVERSATION_URL, json=body)

        assert response.status_code == 200, response.text
        context = captured[0].studio_context
        assert context is not None
        assert (context.course_key, context.surface, context.block_key) == (COURSE_KEY, "unit", UNIT)

    async def test_a_turn_outside_studio_gives_the_models_no_course(
        self, client: AsyncClient, llm_config_id: int
    ) -> None:
        captured: list[PlannerSetup] = []

        with patch(GET_PROVIDER, get_provider_stub()), patch(COMPLETE_TURN, partial(capture_planner_setup, captured)):
            await client.post(START_CONVERSATION_URL, json=get_turn_body(llm_config_id))

        assert captured[0].studio_context is None


async def capture_planner_setup(
    captured: list[PlannerSetup],
    messages: list[dict[str, Any]],
    provider: Any,
    max_tool_executions: int,
    *,
    planner_setup: PlannerSetup,
) -> dict[str, Any]:
    """Stand in for ``complete_turn``, keeping the planner's inputs in ``captured``."""
    captured.append(planner_setup)
    return get_turn_answer()
