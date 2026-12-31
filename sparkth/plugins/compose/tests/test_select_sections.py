"""A tool selects document sections, and Compose adds them to the turn's context when the agent's step ends."""

import asyncio
import json
from collections.abc import Iterator
from contextvars import Context as ContextVarsContext
from dataclasses import replace
from unittest.mock import MagicMock, patch
from uuid import UUID

import pytest
from httpx import AsyncClient
from langchain_core.messages import AIMessage
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.auth import bind_current_user_id
from sparkth.lib.llm import BaseChatProvider, get_provider
from sparkth.lib.mcp.exceptions import ToolFailure
from sparkth.lib.mcp.hooks import Tool
from sparkth.lib.models import User
from sparkth.lib.rag import SectionRef, bind_readable_document_ids
from sparkth.plugins.compose.constants import (
    NO_SECTION_FOUND,
    REPORT_STEP_OUTCOME_CALLBACK_NAME,
    SECTION_SELECTION_FAILED,
    SECTIONS_FOUND_HEADING,
)
from sparkth.plugins.compose.context import Context, bind_context
from sparkth.plugins.compose.lib.constants import SHOW_PLAN_TOOL_NAME
from sparkth.plugins.compose.lib.context import DocumentSections, SectionSelection, select_sections
from sparkth.plugins.compose.lib.exceptions import NoRunningTurn
from sparkth.plugins.compose.llm import complete_turn, stream_turn
from sparkth.plugins.compose.models import Conversation, ConversationAttachment
from sparkth.plugins.compose.planner import PlannerSetup
from sparkth.plugins.compose.tests.conftest import OTHER_AGENT, STUB_AGENT, registered_agent
from sparkth.plugins.compose.tests.helpers import (
    RecordingChatModel,
    build_conversation_turn_url,
    cap_context_tokens,
    finished_step,
    hand_off,
    handing_off_to,
    planning,
    returned_to_planner_step,
    seed_biology_document,
    seed_conversation,
    seed_llm_config,
    stored_messages,
)

# The headings of the only section the seeded document has.
NUCLEUS = SectionRef(chapter="Cells", section="Nucleus")
# The headings of a section the seeded document does not have.
PLANTS = SectionRef(chapter="Plants")


def _create_selection(*sections: SectionRef, document_id: int = 10) -> SectionSelection:
    """Create a selection of sections of one document.

    Args:
        sections: The headings of each section. None stands for a search that found nothing.
        document_id: The document the sections belong to.

    Returns:
        The selection.
    """
    return SectionSelection(documents=[DocumentSections(document_id=document_id, sections=list(sections))])


@pytest.fixture(autouse=True)
async def _seed(session: AsyncSession) -> None:
    """Seed document 10, Biology.pdf, of the requesting user, with one Nucleus chunk.

    Args:
        session: The database session to write through.
    """
    bind_current_user_id(1)
    await seed_biology_document(session, 1, [(NUCLEUS, "DNA.")])


@pytest.fixture
def cap_of_1_token(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Cap the context at 1 token, which leaves no room for the seeded chunk.

    Args:
        monkeypatch: Sets the cap for the test.
    """
    with cap_context_tokens(monkeypatch, 1):
        yield


@pytest.fixture
def context() -> Context:
    """Bind an empty context, as a running turn does.

    Returns:
        The bound context.
    """
    context = Context()
    bind_context(context)
    return context


async def test_a_found_selection_is_pending_and_summarised(context: Context) -> None:
    selection = _create_selection(NUCLEUS)

    summary = await select_sections(selection)

    assert summary == f"{SECTIONS_FOUND_HEADING}\n- Biology.pdf: Cells / Nucleus"
    assert context.pending_selections == [selection]
    assert context.documents.sections == []


async def test_a_section_already_in_the_context_is_pending_and_listed(context: Context) -> None:
    selection = _create_selection(NUCLEUS)
    await context.documents.add_selected_sections(selection)
    sections = list(context.documents.sections)

    summary = await select_sections(selection)

    assert summary == f"{SECTIONS_FOUND_HEADING}\n- Biology.pdf: Cells / Nucleus"
    assert context.pending_selections == [selection]
    assert context.documents.sections == sections


async def test_a_search_that_found_nothing_is_pending(context: Context) -> None:
    nothing_found = _create_selection()

    summary = await select_sections(nothing_found)

    assert summary == NO_SECTION_FOUND
    assert context.pending_selections == [nothing_found]
    assert context.documents.sections == []


async def test_a_selection_with_some_sections_found_lists_only_those(context: Context) -> None:
    selection = _create_selection(NUCLEUS, PLANTS)

    summary = await select_sections(selection)

    assert summary == f"{SECTIONS_FOUND_HEADING}\n- Biology.pdf: Cells / Nucleus"
    assert context.pending_selections == [selection]
    assert context.documents.sections == []


@pytest.mark.parametrize(
    "selection",
    [SectionSelection(), _create_selection(PLANTS), _create_selection(NUCLEUS, document_id=11)],
    ids=["no_documents", "unknown_section", "unknown_document"],
)
async def test_a_selection_whose_sections_are_not_found_fails(selection: SectionSelection, context: Context) -> None:
    with pytest.raises(ToolFailure) as failure:
        await select_sections(selection)

    assert str(failure.value) == SECTION_SELECTION_FAILED
    assert context.pending_selections == []
    assert context.documents.sections == []


async def test_a_section_not_found_fails_when_the_context_has_another_section(context: Context) -> None:
    await context.documents.add_selected_sections(_create_selection(NUCLEUS))
    sections = list(context.documents.sections)

    with pytest.raises(ToolFailure) as failure:
        await select_sections(_create_selection(PLANTS))

    assert str(failure.value) == SECTION_SELECTION_FAILED
    assert context.pending_selections == []
    assert context.documents.sections == sections


async def test_sections_of_a_document_that_is_not_attached_fail(context: Context) -> None:
    bind_readable_document_ids([])

    with pytest.raises(ToolFailure) as failure:
        await select_sections(_create_selection(NUCLEUS))

    assert str(failure.value) == SECTION_SELECTION_FAILED
    assert context.pending_selections == []
    assert context.documents.sections == []


@pytest.mark.usefixtures("cap_of_1_token")
async def test_a_section_over_the_token_cap_fails(context: Context) -> None:
    with pytest.raises(ToolFailure) as failure:
        await select_sections(_create_selection(NUCLEUS))

    assert str(failure.value) == SECTION_SELECTION_FAILED
    assert context.pending_selections == []
    assert context.documents.sections == []


async def test_outside_a_turn_no_context_is_bound() -> None:
    selecting = asyncio.create_task(select_sections(_create_selection(NUCLEUS)), context=ContextVarsContext())

    with pytest.raises(NoRunningTurn):
        await selecting


# An agent like any other, whose one tool selects sections.
SELECTING_AGENT = replace(STUB_AGENT, tools=(Tool(select_sections),))
# The reply of the agent's model that calls the tool with the Nucleus section.
SELECT_THE_NUCLEUS = AIMessage(
    "", tool_calls=[{"name": "select_sections", "args": _create_selection(NUCLEUS).model_dump(), "id": "select"}]
)
# The reply of the agent's model that reports that its step has failed.
FAILED_STEP = AIMessage(
    "I could not finish.",
    tool_calls=[{"name": REPORT_STEP_OUTCOME_CALLBACK_NAME, "args": {"outcome": "failed"}, "id": "report"}],
)
# The messages of a turn that asks about the Nucleus section.
TURN = [{"role": "user", "content": "What does the nucleus hold?"}]


def _create_agent_model(*replies: AIMessage) -> RecordingChatModel:
    """Create the agents' model, which gives its replies in order.

    Args:
        replies: What the model replies to each call.

    Returns:
        The model.
    """
    return RecordingChatModel(messages=iter(replies), disable_streaming=True)


def _create_provider(agent_model: RecordingChatModel, monkeypatch: pytest.MonkeyPatch) -> BaseChatProvider:
    """Create a provider whose agents run on one model.

    Args:
        agent_model: The model of every agent.
        monkeypatch: Replaces the provider's model for the test.

    Returns:
        The provider.
    """
    provider = get_provider("anthropic", "test-key", "claude-sonnet-5")
    monkeypatch.setattr(provider, "_create_llm", lambda streaming=False, callbacks=None: agent_model)
    return provider


@pytest.fixture
def planner_setup() -> PlannerSetup:
    """Create the planner of a turn that hands every message to the selecting agent, with its context bound.

    Returns:
        The planner's setup.
    """
    planner_setup = handing_off_to(SELECTING_AGENT)
    bind_context(planner_setup.context)
    return planner_setup


@pytest.mark.parametrize(
    "last_reply", [finished_step("I found it."), AIMessage("I found it.")], ids=["finished", "in_progress"]
)
async def test_a_selection_is_added_when_the_step_ends_and_returned_with_the_turn(
    last_reply: AIMessage, planner_setup: PlannerSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _create_provider(_create_agent_model(SELECT_THE_NUCLEUS, last_reply), monkeypatch)

    reply = await complete_turn(TURN, provider, 50, planner_setup=planner_setup)

    [selecting] = [call for call in reply.tool_executions if call["tool"] == "select_sections"]
    assert selecting["failure"] is None
    assert selecting["output"] == f"{SECTIONS_FOUND_HEADING}\n- Biology.pdf: Cells / Nucleus"
    assert reply.section_selections == [_create_selection(NUCLEUS)]
    assert reply.content == "I found it."
    assert "DNA." in planner_setup.context.documents.format()
    assert planner_setup.context.pending_selections == []


async def test_the_next_step_and_the_planner_read_the_sections_and_the_agent_that_selected_them_does_not(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    steps = [{"agent": SELECTING_AGENT.name, "task": "Find it"}, {"agent": OTHER_AGENT.name, "task": "Explain it"}]
    planner_model = _create_agent_model(
        AIMessage("", tool_calls=[{"name": SHOW_PLAN_TOOL_NAME, "args": {"steps": steps}, "id": "plan"}]),
        *(
            AIMessage(
                "", tool_calls=[{"name": step["agent"], "args": {"request": "Go ahead.", "step": number}, "id": "hand"}]
            )
            for number, step in enumerate(steps, start=1)
        ),
        AIMessage(""),
    )
    agent_model = _create_agent_model(
        SELECT_THE_NUCLEUS, finished_step("I found it."), finished_step("It holds the DNA.")
    )
    planner_setup = PlannerSetup([SELECTING_AGENT, OTHER_AGENT], planner_model, None)
    bind_context(planner_setup.context)

    await complete_turn(TURN, _create_provider(agent_model, monkeypatch), 50, planner_setup=planner_setup)

    text = planner_setup.context.documents.format()
    assert "DNA." in text
    reads_the_sections = [any(text in str(message.content) for message in call) for call in agent_model.seen]
    assert reads_the_sections == [False, False, True]
    assert any(text in str(message.content) for message in planner_model.seen[-1])


@pytest.mark.parametrize("last_reply", [FAILED_STEP, returned_to_planner_step()], ids=["failed", "returned_to_planner"])
async def test_a_step_that_did_not_do_its_work_adds_nothing_and_reports_no_search(
    last_reply: AIMessage, planner_setup: PlannerSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _create_provider(_create_agent_model(SELECT_THE_NUCLEUS, last_reply), monkeypatch)

    reply = await complete_turn(TURN, provider, 50, planner_setup=planner_setup)

    assert reply.section_selections == []
    assert planner_setup.context.documents.sections == []
    assert planner_setup.context.pending_selections == []


async def test_a_step_whose_last_tool_call_failed_adds_nothing_and_reports_no_search(
    planner_setup: PlannerSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    select_the_plants = AIMessage(
        "",
        tool_calls=[
            {"name": "select_sections", "args": _create_selection(PLANTS).model_dump(), "id": "select_the_plants"}
        ],
    )
    provider = _create_provider(
        _create_agent_model(SELECT_THE_NUCLEUS, select_the_plants, finished_step("I found it.")), monkeypatch
    )

    reply = await complete_turn(TURN, provider, 50, planner_setup=planner_setup)

    assert reply.section_selections == []
    assert planner_setup.context.documents.sections == []


async def test_each_selection_of_a_step_is_reported_and_a_section_is_added_once(
    planner_setup: PlannerSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    select_again = AIMessage("", tool_calls=[{**SELECT_THE_NUCLEUS.tool_calls[0], "id": "select_again"}])
    provider = _create_provider(
        _create_agent_model(SELECT_THE_NUCLEUS, select_again, finished_step("I found it.")), monkeypatch
    )

    reply = await complete_turn(TURN, provider, 50, planner_setup=planner_setup)

    assert reply.section_selections == [_create_selection(NUCLEUS), _create_selection(NUCLEUS)]
    assert len(planner_setup.context.documents.sections) == 1


async def test_the_search_is_reported_after_the_tool_ends_with_the_sections_in_the_context(
    planner_setup: PlannerSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _create_provider(_create_agent_model(SELECT_THE_NUCLEUS, finished_step("I found it.")), monkeypatch)

    reported = [
        (event["type"], len(planner_setup.context.documents.sections))
        async for event in stream_turn(TURN, provider, 50, planner_setup=planner_setup)
        if event["type"] == "documents_searched" or event.get("name") == "select_sections"
    ]

    assert reported == [("tool_start", 0), ("tool_end", 0), ("documents_searched", 1)]


@pytest.mark.parametrize("stream", [False, True], ids=["non_streaming", "streaming"])
async def test_sections_a_tool_selects_are_saved_with_the_reply(
    stream: bool, client: AsyncClient, current_user: User, session: AsyncSession
) -> None:
    user_id = current_user.id or 1
    config_id = await seed_llm_config(session, user_id)
    conversation_uuid = await seed_conversation(session, user_id)
    conversation = (
        await session.exec(select(Conversation).where(col(Conversation.uuid) == UUID(conversation_uuid)))
    ).one()
    session.add(ConversationAttachment(conversation_id=conversation.id or 0, document_id=10))
    await session.commit()
    provider = MagicMock(model="gpt-4o", provider_name="openai")
    provider.create_llm.return_value = _create_agent_model(SELECT_THE_NUCLEUS, finished_step("I found it."))

    with (
        registered_agent("stub", SELECTING_AGENT),
        patch(
            "sparkth.plugins.compose.routes.utils.turn.get_provider",
            side_effect=planning(provider, hand_off(SELECTING_AGENT)),
        ),
    ):
        response = await client.post(
            build_conversation_turn_url(conversation_uuid),
            json={"llm_config_id": config_id, "messages": TURN, "stream": stream},
        )

    assert response.status_code == 200
    reply = (await stored_messages(session, conversation_uuid))[-1]
    metadata = json.loads(reply.model_metadata or "{}")
    assert reply.content == "I found it."
    assert metadata["context_documents"] == [
        {
            "document_id": 10,
            "name": "Biology.pdf",
            "sections": [{"chapter": "Cells", "section": "Nucleus", "subsection": None}],
        }
    ]
    if stream:
        assert {"name": "select_sections", "status": "done"} in metadata["tool_calls"]
