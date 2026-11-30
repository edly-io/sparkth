"""Fixtures shared by the Compose plugin's tests."""

import gc
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager

import pytest
from httpx import AsyncClient

from sparkth.lib.compose.hooks import Agent, register_agent
from sparkth.lib.plugins import SparkthPlugin
from sparkth.plugins.compose.detached import join_live_tasks
from sparkth.plugins.compose.tools import get_tool_registry

STUB_AGENT = Agent("stub", "Stub agent", "Stub scope text.", "STUB SECTION", "Stubbing…")
OTHER_AGENT = Agent("other", "Other agent", "Other scope text.", "OTHER SECTION", "Othering…")
LMS_AGENT = Agent("lms", "LMS agent", "LMS scope text.", "LMS SECTION", "Publishing…", runs_lms_operations=True)


@pytest.fixture
def client(client: AsyncClient, default_user_roles: object) -> AsyncClient:
    """Seeds user 1's default roles for every test that makes a request, and returns the shared ``client``."""
    return client


@pytest.fixture(autouse=True)
async def drain_detached_emits() -> AsyncIterator[None]:
    """Join the detached tasks a request leaves running, before the engine goes.

    Otherwise one can still be writing when the fixtures tear the database down, surfacing as
    an error in whatever test runs next. Autouse: any test driving a turn can leak one.
    """
    yield
    await join_live_tasks()


@contextmanager
def registered_agent(plugin_name: str, agent: Agent) -> Iterator[Agent]:
    """Register ``agent`` on a throwaway plugin; the entry goes when the plugin is collected."""
    plugin = SparkthPlugin(plugin_name)
    register_agent(plugin, agent)
    yield agent
    del plugin
    gc.collect()


@pytest.fixture
def stub_agent() -> Iterator[Agent]:
    """An enabled agent, gone when its plugin is collected."""
    with registered_agent("stub", STUB_AGENT) as agent:
        yield agent


@pytest.fixture
def other_agent() -> Iterator[Agent]:
    """An enabled agent of a second plugin, gone when its plugin is collected."""
    with registered_agent("other", OTHER_AGENT) as agent:
        yield agent


@pytest.fixture
def lms_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every tool comes from an LMS plugin, which gives Compose no agent, so every tool is an operation."""
    monkeypatch.setattr(get_tool_registry(), "plugin_for", lambda _name: "lms")
