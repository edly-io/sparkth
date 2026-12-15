"""Tests for a turn that only shows its plan, and for the turn that runs the plan once the author approved it."""

import json
from collections.abc import Iterator
from itertools import repeat
from typing import Any, cast
from unittest.mock import MagicMock, patch
from uuid import uuid4

import httpx
import pytest
from httpx import AsyncClient
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from pydantic import ValidationError
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.audit.events import AuditModelInfo
from sparkth.lib.testing import ScriptedChatModel
from sparkth.plugins.compose.context import Context
from sparkth.plugins.compose.enums import TurnEventType, TurnMode
from sparkth.plugins.compose.lib.constants import SHOW_PLAN_TOOL_NAME
from sparkth.plugins.compose.llm import build_turn_agent
from sparkth.plugins.compose.planner import AgentGraph, ExistingPlan, PlannedStep, build_planner
from sparkth.plugins.compose.planner.turn_activity import TurnActivity
from sparkth.plugins.compose.planner.types import PlanSnapshot
from sparkth.plugins.compose.routes.utils.live_turns import claim_conversation, release_conversation
from sparkth.plugins.compose.schemas import ConversationTurnRequest
from sparkth.plugins.compose.tests.conftest import OTHER_AGENT, STUB_AGENT
from sparkth.plugins.compose.tests.helpers import (
    START_CONVERSATION_URL,
    RecordingChatModel,
    answering_model,
    build_conversation_turn_url,
    finished_step,
    planning,
    seed_llm_config,
    shown_plan,
    stored_messages,
)

CONTEXT = AuditModelInfo("anthropic", "claude-sonnet-5")
GET_PROVIDER = "sparkth.plugins.compose.routes.utils.turn.get_provider"
WRITE = PlannedStep(STUB_AGENT.name, "Write the lesson")
BUILD = PlannedStep(OTHER_AGENT.name, "Build the activity")
PLAN_GONE = "This plan is no longer waiting to be run. Ask for a new plan."


def get_plan_call(*steps: PlannedStep) -> dict[str, Any]:
    """A call to the plan tool with ``steps``."""
    args = {"steps": [{"agent": step.agent, "task": step.task} for step in steps]}
    return {"name": SHOW_PLAN_TOOL_NAME, "args": args, "id": "plan"}


def get_hand_off(agent: str, step: int | None = None, call_id: str = "call_1") -> dict[str, Any]:
    args: dict[str, Any] = {"request": "Go ahead."} if step is None else {"request": "Go ahead.", "step": step}
    return {"name": agent, "args": args, "id": call_id}


def get_planner_model(*replies: AIMessage) -> RecordingChatModel:
    """The planner's model, answering with ``replies`` in turn and then with nothing, which ends the turn."""
    return RecordingChatModel(messages=iter([*replies, AIMessage("")]), disable_streaming=True)


def get_agent_graph(agent: Any, model: ScriptedChatModel) -> AgentGraph:
    return AgentGraph(agent, build_turn_agent(model, [], "Agent prompt.", 50, name=agent.name, context=Context()))


async def run_planner(
    planner_model: ScriptedChatModel,
    agents: list[AgentGraph],
    reported: list[dict[str, Any]],
    **planner: Any,
) -> list[AnyMessage]:
    """Stream the planner the way a turn does, starting each step it reports, and return its messages."""
    graph = build_planner(planner_model, agents, planner.pop("existing_plan", None), Context(), **planner)
    messages: list[AnyMessage] = []
    stream = graph.astream(
        {"messages": [HumanMessage("A lesson and an activity on photosynthesis.")]},
        context=CONTEXT,
        stream_mode=["custom", "values"],
        subgraphs=True,
    )
    async for namespace, mode, chunk in stream:
        if mode == "custom":
            go = cast(dict[str, Any], chunk).pop("go", None)
            if go is not None:
                go.set()
            reported.append(cast(dict[str, Any], chunk))
        elif not namespace:
            messages = cast(dict[str, Any], chunk)["messages"]
    return messages


def get_rejections(messages: list[AnyMessage]) -> list[str]:
    return [message.text for message in messages if isinstance(message, ToolMessage) and message.status == "error"]


class TestAPlanOnlyPlanner:
    async def test_the_turn_ends_once_the_plan_is_shown_and_no_step_runs(self) -> None:
        planner_model = get_planner_model(
            AIMessage("", tool_calls=[get_plan_call(WRITE, BUILD)]),
            AIMessage("", tool_calls=[get_hand_off(STUB_AGENT.name, 1)]),
        )
        stub_model = RecordingChatModel(messages=iter([AIMessage("Here is the lesson.")]))
        agents = [get_agent_graph(STUB_AGENT, stub_model), get_agent_graph(OTHER_AGENT, answering_model("never"))]
        reported: list[dict[str, Any]] = []

        messages = await run_planner(planner_model, agents, reported, mode=TurnMode.PLAN_ONLY)

        assert isinstance(messages[-1], ToolMessage) and messages[-1].artifact == [WRITE, BUILD]
        assert len(planner_model.seen) == 1
        assert stub_model.seen == []
        assert [event["type"] for event in reported if event["type"] == TurnEventType.PLAN_STEP] == []

    async def test_a_plan_of_one_step_is_shown(self) -> None:
        planner_model = get_planner_model(AIMessage("", tool_calls=[get_plan_call(WRITE)]))

        messages = await run_planner(
            planner_model, [get_agent_graph(STUB_AGENT, answering_model("never"))], [], mode=TurnMode.PLAN_ONLY
        )

        assert isinstance(messages[-1], ToolMessage) and messages[-1].artifact == [WRITE]

    async def test_a_plan_of_one_step_is_still_refused_in_a_turn_that_runs(self) -> None:
        planner_model = get_planner_model(AIMessage("", tool_calls=[get_plan_call(WRITE)]))

        messages = await run_planner(planner_model, [get_agent_graph(STUB_AGENT, answering_model("never"))], [])

        assert len(get_rejections(messages)) == 1

    async def test_a_step_asked_for_before_the_plan_is_held_back_and_the_planner_is_told_to_plan(self) -> None:
        planner_model = get_planner_model(
            AIMessage("", tool_calls=[get_hand_off(STUB_AGENT.name)]),
            AIMessage("", tool_calls=[get_plan_call(WRITE)]),
        )
        stub_model = RecordingChatModel(messages=iter([AIMessage("Here is the lesson.")]))
        reported: list[dict[str, Any]] = []

        messages = await run_planner(
            planner_model, [get_agent_graph(STUB_AGENT, stub_model)], reported, mode=TurnMode.PLAN_ONLY
        )

        [rejection] = get_rejections(messages)
        assert "the author wants to see the plan first" in rejection
        assert stub_model.seen == []
        assert [event["type"] for event in reported if event["type"] == TurnEventType.ROUTED] == []
        assert isinstance(messages[-1], ToolMessage) and messages[-1].artifact == [WRITE]

    async def test_small_talk_is_still_answered(self) -> None:
        planner_model = get_planner_model(AIMessage("Hello! I can plan a course with you."))

        messages = await run_planner(
            planner_model, [get_agent_graph(STUB_AGENT, answering_model("never"))], [], mode=TurnMode.PLAN_ONLY
        )

        assert messages[-1].text == "Hello! I can plan a course with you."

    async def test_the_planner_is_told_that_only_the_plan_is_wanted(self) -> None:
        planner_model = get_planner_model(AIMessage("", tool_calls=[get_plan_call(WRITE)]))

        await run_planner(
            planner_model, [get_agent_graph(STUB_AGENT, answering_model("never"))], [], mode=TurnMode.PLAN_ONLY
        )

        prompt = str(planner_model.seen[0][0].content)
        assert "PLAN ONLY" in prompt
        assert "even when it has a single step" in prompt

    async def test_an_agent_in_progress_is_not_handed_the_message(self) -> None:
        planner_model = get_planner_model(AIMessage("", tool_calls=[get_plan_call(WRITE)]))
        stub_model = RecordingChatModel(messages=iter([AIMessage("Carrying on.")]))

        await run_planner(
            planner_model,
            [get_agent_graph(STUB_AGENT, stub_model)],
            [],
            mode=TurnMode.PLAN_ONLY,
            agent_in_progress=STUB_AGENT.name,
        )

        assert stub_model.seen == []
        assert len(planner_model.seen) == 1


class TestAnApprovedPlan:
    WAITING = ExistingPlan((WRITE, BUILD), current_step=1, has_current_step_run=False)

    async def test_its_first_step_runs_before_the_planner_is_asked_anything(self) -> None:
        planner_model = get_planner_model()
        stub_model = RecordingChatModel(messages=iter([finished_step("Here is the lesson.")]))
        other_model = RecordingChatModel(messages=iter([AIMessage("never")]))
        reported: list[dict[str, Any]] = []

        await run_planner(
            planner_model,
            [get_agent_graph(STUB_AGENT, stub_model), get_agent_graph(OTHER_AGENT, other_model)],
            reported,
            existing_plan=self.WAITING,
            is_plan_approved=True,
        )

        steps = [(event["number"], event["ran"]) for event in reported if event["type"] == TurnEventType.PLAN_STEP]
        assert steps == [(1, False), (1, True)]
        assert len(stub_model.seen) == 1
        assert "Write the lesson" in str(stub_model.seen[0][-1].content)
        assert len(planner_model.seen) == 1

    async def test_the_planner_can_only_carry_on_with_the_next_step_of_that_plan(self) -> None:
        planner_model = get_planner_model(
            AIMessage("", tool_calls=[get_plan_call(BUILD, WRITE)]),
            AIMessage("", tool_calls=[get_hand_off(STUB_AGENT.name, 2, "call_2")]),
            AIMessage("", tool_calls=[get_hand_off(OTHER_AGENT.name, 2, "call_3")]),
        )
        stub_model = RecordingChatModel(messages=iter([finished_step("Here is the lesson.")]))
        other_model = RecordingChatModel(messages=iter([finished_step("Here is the activity.")]))
        reported: list[dict[str, Any]] = []

        messages = await run_planner(
            planner_model,
            [get_agent_graph(STUB_AGENT, stub_model), get_agent_graph(OTHER_AGENT, other_model)],
            reported,
            existing_plan=self.WAITING,
            is_plan_approved=True,
        )

        assert len(get_rejections(messages)) == 2
        steps = [(event["number"], event["ran"]) for event in reported if event["type"] == TurnEventType.PLAN_STEP]
        assert steps == [(1, False), (1, True), (2, False), (2, True)]
        assert (len(stub_model.seen), len(other_model.seen)) == (1, 1)

    async def test_a_plan_that_was_not_approved_is_left_to_the_planner(self) -> None:
        planner_model = get_planner_model(AIMessage("Shall I start?"))
        stub_model = RecordingChatModel(messages=iter([AIMessage("never")]))

        await run_planner(planner_model, [get_agent_graph(STUB_AGENT, stub_model)], [], existing_plan=self.WAITING)

        assert stub_model.seen == []


class TestThePlanATurnLeavesWaiting:
    def test_a_plan_shown_for_approval_waits_at_its_first_step(self) -> None:
        activity = TurnActivity(None, waits_for_approval=True)

        activity.record(shown_plan([WRITE, BUILD]))

        assert activity.get_plan_in_progress() == ExistingPlan((WRITE, BUILD), 1, has_current_step_run=False)
        assert activity.get_plan_snapshot() == PlanSnapshot((WRITE.task, BUILD.task), 0, False)

    def test_a_plan_shown_in_a_turn_that_runs_but_never_started_is_not_kept(self) -> None:
        activity = TurnActivity(None)

        activity.record(shown_plan([WRITE, BUILD]))

        assert activity.get_plan_in_progress() is None

    def test_a_turn_that_waits_for_approval_and_showed_no_plan_leaves_none(self) -> None:
        assert TurnActivity(None, waits_for_approval=True).get_plan_in_progress() is None

    def test_a_stored_plan_of_one_step_is_a_plan(self) -> None:
        assert ExistingPlan((WRITE,), 1, has_current_step_run=False).steps == (WRITE,)


class TestTheRequest:
    def test_a_turn_runs_unless_it_asks_for_the_plan_only(self) -> None:
        request = ConversationTurnRequest.model_validate({"messages": [{"role": "user", "content": "Hi"}]})

        assert (request.mode, request.approved_plan_id) == (TurnMode.RUN, None)

    @pytest.mark.parametrize(
        "changes",
        [{"mode": "dry_run"}, {"mode": "plan_only", "approved_plan_id": str(uuid4())}, {"approved_plan_id": "plan-1"}],
        ids=["unknown-mode", "approving-while-planning", "id-not-a-uuid"],
    )
    def test_a_request_that_does_not_fit_is_rejected(self, changes: dict[str, Any]) -> None:
        with pytest.raises(ValidationError):
            ConversationTurnRequest.model_validate({"messages": [{"role": "user", "content": "Hi"}], **changes})


def get_stream_events(response: httpx.Response) -> list[dict[str, Any]]:
    """The events of a streamed reply, in order, without its heartbeats."""
    chunks = response.text.split("\n\n")
    return [json.loads(chunk.removeprefix("data: ")) for chunk in chunks if chunk.startswith("data: ")]


def get_provider_stub(agent_reply: AIMessage) -> MagicMock:
    """A provider whose agents' model answers every call with ``agent_reply``, whole: the fake drops tool calls
    when it streams."""
    provider = MagicMock(provider_name="openai", model="gpt-4o")
    provider.create_llm.return_value = RecordingChatModel(messages=repeat(agent_reply), disable_streaming=True)
    return provider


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


@pytest.mark.usefixtures("current_user", "fake_redis", "stub_agent", "other_agent")
class TestThePlanOnlyRoute:
    PLAN_REPLY = AIMessage("", tool_calls=[get_plan_call(WRITE, BUILD)])

    async def show_plan(self, client: AsyncClient, config_id: int, stream: bool = True) -> httpx.Response:
        """Send a first message that asks for the plan only, with a planner that plans two steps."""
        body = {
            "llm_config_id": config_id,
            "messages": [{"role": "user", "content": "A lesson and an activity on photosynthesis."}],
            "mode": "plan_only",
            "stream": stream,
        }
        provider = get_provider_stub(AIMessage("never"))
        with patch(GET_PROVIDER, planning(provider, self.PLAN_REPLY)):
            response = await client.post(START_CONVERSATION_URL, json=body)
        assert provider.create_llm.return_value.seen == []
        return response

    async def approve(
        self, client: AsyncClient, config_id: int, conversation_id: str, plan_id: str, provider: MagicMock
    ) -> httpx.Response:
        """Send the turn that approves ``plan_id``, with a planner that asks for nothing once a step has run."""
        body = {
            "llm_config_id": config_id,
            "messages": [{"role": "user", "content": "Go ahead."}],
            "mode": "run",
            "approved_plan_id": plan_id,
            "stream": True,
        }
        with patch(GET_PROVIDER, planning(provider, AIMessage(""))):
            return await client.post(build_conversation_turn_url(conversation_id), json=body)

    async def test_a_streamed_turn_sends_the_plan_with_its_id_and_runs_nothing(
        self, client: AsyncClient, session: AsyncSession
    ) -> None:
        config_id = await seed_llm_config(session, 1)

        response = await self.show_plan(client, config_id)

        events = get_stream_events(response)
        done = events[-1]
        plan = {"tasks": [WRITE.task, BUILD.task], "current_step": 0, "has_current_step_run": False}
        plan_id = done["message"]["plan_id"]
        assert plan_id is not None
        assert events[0] == {"done": False, "status": "plan", "plan": plan, "plan_id": plan_id}
        assert done["message"]["plan"] == plan
        assert done["message"]["content"] == f"1. {WRITE.task}\n2. {BUILD.task}"
        assert done["message"]["tool_calls"] is None
        assert all(event.get("status") not in ("step", "tool_call") for event in events)

        reply = (await stored_messages(session, done["conversation_id"]))[-1]
        metadata = json.loads(reply.model_metadata or "{}")
        assert metadata["plan_id"] == plan_id
        assert (metadata["plan"]["current_step"], metadata["plan"]["has_current_step_run"]) == (1, False)
        reloaded = await client.get(f"{START_CONVERSATION_URL}/{done['conversation_id']}")
        assert reloaded.json()["messages"][-1]["plan_id"] == plan_id

    async def test_a_turn_that_is_not_streamed_returns_the_plan_and_its_id(
        self, client: AsyncClient, session: AsyncSession
    ) -> None:
        config_id = await seed_llm_config(session, 1)

        response = await self.show_plan(client, config_id, stream=False)

        body = response.json()
        assert response.status_code == 200, response.text
        assert body["plan_id"] is not None
        assert body["message"]["content"] == f"1. {WRITE.task}\n2. {BUILD.task}"
        assert body["plan"] == {"tasks": [WRITE.task, BUILD.task], "current_step": 0, "has_current_step_run": False}
        reloaded = await client.get(f"{START_CONVERSATION_URL}/{body['conversation_id']}")
        assert reloaded.json()["messages"][-1]["plan_id"] == body["plan_id"]
        assert reloaded.json()["messages"][-1]["plan"] == body["plan"]

    async def test_a_turn_that_runs_carries_no_plan_id(self, client: AsyncClient, session: AsyncSession) -> None:
        config_id = await seed_llm_config(session, 1)
        body = {"llm_config_id": config_id, "messages": [{"role": "user", "content": "Hi"}], "stream": True}

        with patch(GET_PROVIDER, planning(get_provider_stub(AIMessage("never")), AIMessage("Hello!"))):
            response = await client.post(START_CONVERSATION_URL, json=body)

        assert get_stream_events(response)[-1]["message"]["plan_id"] is None

    async def test_approving_the_plan_runs_its_first_step_and_the_plan_moves_on(
        self, client: AsyncClient, session: AsyncSession
    ) -> None:
        config_id = await seed_llm_config(session, 1)
        shown = get_stream_events(await self.show_plan(client, config_id))[-1]
        provider = get_provider_stub(finished_step("Here is the lesson."))

        response = await self.approve(
            client, config_id, shown["conversation_id"], shown["message"]["plan_id"], provider
        )

        events = get_stream_events(response)
        done = events[-1]
        assert done["message"]["content"] == "Here is the lesson."
        assert done["message"]["plan"]["current_step"] == 1
        assert done["message"]["plan"]["has_current_step_run"] is True
        assert done["message"]["plan_id"] is None
        assert {"done": False, "status": "step", "step_status": "Stubbing…"} in events

    async def test_a_plan_can_be_approved_only_once(self, client: AsyncClient, session: AsyncSession) -> None:
        config_id = await seed_llm_config(session, 1)
        shown = get_stream_events(await self.show_plan(client, config_id))[-1]
        conversation_id, plan_id = shown["conversation_id"], shown["message"]["plan_id"]
        await self.approve(client, config_id, conversation_id, plan_id, get_provider_stub(finished_step("Done.")))

        again = await self.approve(client, config_id, conversation_id, plan_id, get_provider_stub(AIMessage("never")))

        assert again.status_code == 410
        assert again.json() == {"detail": PLAN_GONE}

    async def test_a_plan_that_is_not_the_one_waiting_cannot_be_approved(
        self, client: AsyncClient, session: AsyncSession
    ) -> None:
        config_id = await seed_llm_config(session, 1)
        shown = get_stream_events(await self.show_plan(client, config_id))[-1]
        provider = get_provider_stub(AIMessage("never"))

        response = await self.approve(client, config_id, shown["conversation_id"], str(uuid4()), provider)

        assert response.status_code == 410
        assert response.json() == {"detail": PLAN_GONE}
        assert provider.create_llm.return_value.seen == []
        assert len(await stored_messages(session, shown["conversation_id"])) == 2

    async def test_a_plan_is_checked_only_once_the_conversation_is_free(
        self, client: AsyncClient, session: AsyncSession
    ) -> None:
        """A reply still being written could change which plan waits, so the check comes after the claim."""
        config_id = await seed_llm_config(session, 1)
        shown = get_stream_events(await self.show_plan(client, config_id))[-1]
        assert claim_conversation(shown["conversation_id"])

        try:
            response = await self.approve(
                client, config_id, shown["conversation_id"], str(uuid4()), get_provider_stub(AIMessage("never"))
            )
        finally:
            release_conversation(shown["conversation_id"])

        assert response.status_code == 409

    async def test_a_first_message_cannot_approve_a_plan(self, client: AsyncClient, session: AsyncSession) -> None:
        body = {
            "llm_config_id": await seed_llm_config(session, 1),
            "messages": [{"role": "user", "content": "Go ahead."}],
            "approved_plan_id": str(uuid4()),
        }

        response = await client.post(START_CONVERSATION_URL, json=body)

        assert response.status_code == 410
        assert response.json() == {"detail": PLAN_GONE}

    async def test_a_request_that_plans_and_approves_at_once_is_rejected(
        self, client: AsyncClient, session: AsyncSession
    ) -> None:
        body = {
            "llm_config_id": await seed_llm_config(session, 1),
            "messages": [{"role": "user", "content": "Go ahead."}],
            "mode": "plan_only",
            "approved_plan_id": str(uuid4()),
        }

        response = await client.post(START_CONVERSATION_URL, json=body)

        assert response.status_code == 422
