"""The status a tool gives the author while it runs and after it ends, and the attempts of a tool that runs again."""

from dataclasses import replace
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from sparkth.lib.llm import get_provider
from sparkth.lib.mcp.exceptions import ToolFailure
from sparkth.lib.mcp.hooks import Tool
from sparkth.lib.testing import ScriptedChatModel
from sparkth.plugins.compose.llm import stream_turn
from sparkth.plugins.compose.tests.conftest import STUB_AGENT
from sparkth.plugins.compose.tests.helpers import handing_off_to

RUNNING = "Checking the plan…"
AFTER = "Preparing the preview…"
AFTER_FAILURE = "Fixing the plan…"

TURN = [{"role": "user", "content": "check it"}]


async def check_plan(count: int) -> str:
    """Check a plan, which fails when it has one item."""
    if count == 1:
        raise ToolFailure("The plan has one item.")
    return "saved"


async def plain_tool() -> str:
    """Do something with no status of its own."""
    return "done"


def _call(name: str, args: dict[str, Any], call_id: str) -> AIMessage:
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": call_id}])


async def _get_tool_events(tool: Tool, *calls: AIMessage, monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Get the tool_start and tool_end events of a streamed turn whose agent's model makes ``calls`` in turn."""
    provider = get_provider("anthropic", "test-key", "claude-sonnet-5")
    model = ScriptedChatModel(messages=iter([*calls, AIMessage("done")]), disable_streaming=True)
    monkeypatch.setattr(provider, "_create_llm", lambda streaming=False, callbacks=None: model)
    turn = stream_turn(TURN, provider, 50, planner_setup=handing_off_to(replace(STUB_AGENT, tools=(tool,))))
    return [event async for event in turn if event["type"] in ("tool_start", "tool_end")]


def _statused_tool() -> Tool:
    return Tool(check_plan, status=RUNNING, status_after=AFTER, status_after_failure=AFTER_FAILURE)


async def test_a_tool_reports_its_status_at_its_start_and_for_the_phase_after_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events = await _get_tool_events(_statused_tool(), _call("check_plan", {"count": 2}, "1"), monkeypatch=monkeypatch)

    assert events == [
        {"type": "tool_start", "name": "check_plan", "status": RUNNING, "attempt": 1},
        {"type": "tool_end", "name": "check_plan", "failure": None, "status": AFTER},
    ]


async def test_a_failed_call_gives_the_status_for_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    events = await _get_tool_events(_statused_tool(), _call("check_plan", {"count": 1}, "1"), monkeypatch=monkeypatch)

    assert [event.get("status") for event in events] == [RUNNING, AFTER_FAILURE]


async def test_a_call_with_arguments_that_do_not_fit_counts_as_an_attempt(monkeypatch: pytest.MonkeyPatch) -> None:
    events = await _get_tool_events(
        _statused_tool(),
        _call("check_plan", {"count": 1}, "1"),
        _call("check_plan", {"count": "many"}, "2"),
        _call("check_plan", {"count": 2}, "3"),
        monkeypatch=monkeypatch,
    )

    starts = [event for event in events if event["type"] == "tool_start"]
    ends = [event for event in events if event["type"] == "tool_end"]
    assert [start["attempt"] for start in starts] == [1, 2, 3]
    # A rejected call is a failure too, so the agent is told to fix the plan.
    assert [end["status"] for end in ends] == [AFTER_FAILURE, AFTER_FAILURE, AFTER]


async def test_a_tool_without_a_status_reports_none(monkeypatch: pytest.MonkeyPatch) -> None:
    events = await _get_tool_events(Tool(plain_tool), _call("plain_tool", {}, "1"), monkeypatch=monkeypatch)

    assert events == [
        {"type": "tool_start", "name": "plain_tool"},
        {"type": "tool_end", "name": "plain_tool", "failure": None},
    ]
