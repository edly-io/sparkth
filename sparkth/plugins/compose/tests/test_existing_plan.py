"""Reading the plan and the agent in progress back from a conversation's saved messages."""

import json
from dataclasses import asdict
from typing import Any

import pytest
from pydantic import TypeAdapter

from sparkth.plugins.compose.constants import MAX_PLAN_STEPS
from sparkth.plugins.compose.enums import ApprovalAnswer
from sparkth.plugins.compose.models import Message
from sparkth.plugins.compose.planner import ExistingPlan, PlannedStep
from sparkth.plugins.compose.planner.types import AgentProposedCall
from sparkth.plugins.compose.routes.utils import (
    get_agent_in_progress_or_none,
    get_approval_answer_or_none,
    get_approved_call_or_none,
    get_saved_value_or_none,
)
from sparkth.plugins.compose.tests.conftest import OTHER_AGENT, STUB_AGENT

STEPS = (PlannedStep(STUB_AGENT.name, "Write the lesson"), PlannedStep(OTHER_AGENT.name, "Write an activity"))
PLAN = ExistingPlan(STEPS, current_step=1)
EXISTING_PLAN = TypeAdapter(ExistingPlan)


def _reply(metadata: dict[str, Any] | None, *, is_error: bool = False) -> Message:
    """A saved reply with ``metadata``, or an error message when ``is_error``."""
    return Message(
        conversation_id=1,
        role="assistant",
        content="Who are your learners?",
        model_metadata=json.dumps(metadata) if metadata is not None else None,
        is_error=is_error,
    )


@pytest.mark.parametrize(
    ("current", "has_current_step_run"),
    [(1, True), (2, True), (2, False)],
    ids=["first_step", "last_step", "a_step_that_never_ran"],
)
def test_a_saved_plan_reads_back_as_it_was(current: int, has_current_step_run: bool) -> None:
    plan = ExistingPlan(STEPS, current, has_current_step_run)

    assert get_saved_value_or_none([_reply({"plan": asdict(plan)})], "plan", EXISTING_PLAN) == plan


@pytest.mark.parametrize(
    "stored",
    [
        "soon",
        {"steps": [], "current_step": 1},
        {"steps": [{"agent": "a"}, {"agent": "b"}], "current_step": 1},
        {"steps": [asdict(step) for step in STEPS], "current_step": 0},
        {"steps": [asdict(step) for step in STEPS], "current_step": 3},
        {"steps": [asdict(STEPS[0])] * (MAX_PLAN_STEPS + 1), "current_step": 1},
    ],
    ids=["not_a_plan", "no_steps", "half_a_step", "before_its_first_step", "past_its_last_step", "too_many_steps"],
)
def test_a_saved_plan_that_is_not_whole_holds_none(stored: object) -> None:
    assert get_saved_value_or_none([_reply({"plan": stored})], "plan", EXISTING_PLAN) is None


@pytest.mark.parametrize("metadata", [None, {}], ids=["no_metadata", "no_plan"])
def test_metadata_without_a_plan_holds_none(metadata: dict[str, Any] | None) -> None:
    assert get_saved_value_or_none([_reply(metadata)], "plan", EXISTING_PLAN) is None


def test_an_error_message_is_not_the_latest_reply() -> None:
    """A failed turn saves its partial reply, plan included, before the error message."""
    failed = _reply(None, is_error=True)

    assert get_saved_value_or_none([_reply({"plan": asdict(PLAN)}), failed], "plan", EXISTING_PLAN) == PLAN


def test_a_latest_reply_without_a_plan_hides_an_earlier_one() -> None:
    assert get_saved_value_or_none([_reply({"plan": asdict(PLAN)}), _reply({})], "plan", EXISTING_PLAN) is None


def test_metadata_that_is_not_json_holds_none() -> None:
    reply = Message(conversation_id=1, role="assistant", content="Who are your learners?", model_metadata="{not json")

    assert get_saved_value_or_none([reply], "plan", EXISTING_PLAN) is None


AGENTS = (STUB_AGENT, OTHER_AGENT)


def test_a_saved_agent_in_progress_reads_back() -> None:
    assert get_agent_in_progress_or_none([_reply({"agent_in_progress": STUB_AGENT.name})], AGENTS) == STUB_AGENT.name


@pytest.mark.parametrize("messages", [[], [_reply(None)], [_reply({})]], ids=["no_reply", "no_metadata", "no_agent"])
def test_a_conversation_without_a_saved_agent_in_progress_holds_none(messages: list[Message]) -> None:
    assert get_agent_in_progress_or_none(messages, AGENTS) is None


def test_an_error_message_does_not_hide_the_agent_in_progress() -> None:
    messages = [_reply({"agent_in_progress": STUB_AGENT.name}), _reply(None, is_error=True)]

    assert get_agent_in_progress_or_none(messages, AGENTS) == STUB_AGENT.name


def test_an_agent_in_progress_the_turn_no_longer_has_holds_none() -> None:
    assert get_agent_in_progress_or_none([_reply({"agent_in_progress": STUB_AGENT.name})], [OTHER_AGENT]) is None


PROPOSED = {"name": "delete_page", "args": {"course_id": 1, "page_url": "intro"}}
PROPOSED_CALL = AgentProposedCall("delete_page", {"course_id": 1, "page_url": "intro"})


@pytest.mark.parametrize("answer", ["Confirm", " Confirm\n"], ids=["the_choice", "with_spaces_around_it"])
def test_the_confirm_choice_approves_the_call_saved_with_the_latest_reply(answer: str) -> None:
    assert get_approved_call_or_none([_reply({"agent_proposed_call": PROPOSED})], answer) == PROPOSED_CALL


@pytest.mark.parametrize("answer", ["confirm", "Yes", "Confirm it", "Cancel", ""])
def test_any_other_answer_approves_no_call(answer: str) -> None:
    assert get_approved_call_or_none([_reply({"agent_proposed_call": PROPOSED})], answer) is None


@pytest.mark.parametrize(
    "messages",
    [[], [_reply({})], [_reply({"agent_proposed_call": {"name": 1}})], [_reply({"agent_proposed_call": "x"})]],
    ids=["no_reply", "no_call", "a_call_that_cannot_be_read", "not_a_call"],
)
def test_confirm_approves_no_call_when_the_latest_reply_has_none_to_read(messages: list[Message]) -> None:
    assert get_approved_call_or_none(messages, "Confirm") is None


@pytest.mark.parametrize(
    ("author_message", "approved_call", "answer"),
    [
        ("Confirm", PROPOSED_CALL, ApprovalAnswer.APPROVED),
        (" Cancel\n", None, ApprovalAnswer.CANCELLED),
        ("Not yet", None, ApprovalAnswer.OTHER),
        # Confirm approves nothing once the agent that proposed the call is gone.
        ("Confirm", None, ApprovalAnswer.OTHER),
    ],
    ids=["approved", "cancelled", "another_message", "confirm_that_approved_nothing"],
)
def test_the_answer_to_a_proposed_call_is_approved_cancelled_or_other(
    author_message: str, approved_call: AgentProposedCall | None, answer: ApprovalAnswer
) -> None:
    messages = [_reply({"agent_proposed_call": PROPOSED})]

    assert get_approval_answer_or_none(messages, author_message, approved_call) == answer


@pytest.mark.parametrize("messages", [[], [_reply({})]], ids=["no_reply", "no_call"])
def test_there_is_no_answer_when_no_call_was_waiting(messages: list[Message]) -> None:
    assert get_approval_answer_or_none(messages, "Cancel", None) is None


def test_confirm_approves_only_the_call_of_the_latest_reply() -> None:
    messages = [_reply({"agent_proposed_call": PROPOSED}), _reply({"agent_in_progress": STUB_AGENT.name})]

    assert get_approved_call_or_none(messages, "Confirm") is None
