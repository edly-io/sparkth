"""Tests for reading a unit in a Studio session: its components come back with their content."""

import asyncio
import json
from collections.abc import Sequence
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import unquote

import pytest

from sparkth.plugins.openedx.constants import (
    STUDIO_COMPONENT_CONTENT_MAX_CHARS,
    STUDIO_CONTENT_READS_AT_ONCE,
    STUDIO_UNIT_CONTENT_MAX_CHARS,
)
from sparkth.plugins.openedx.schemas import BlockContentArgs
from sparkth.plugins.openedx.tests.studio_helpers import COURSE_KEY, UNIT
from sparkth.plugins.openedx.tests.test_studio_tools import (  # noqa: F401
    get_context,
    open_studio_session,
    registered_site,
)
from sparkth.plugins.openedx.tools import openedx_get_block_contentstore

SUBSECTION = "block-v1:Acme+BIO101+2027+type@sequential+block@sub1"
CUT_MARKER = "[Cut here: the rest of this component was left out. Read it on its own to see all of it.]"
LEFT_OUT = "Its content was left out to keep this answer short. Read it on its own with openedx_get_block_contentstore."
NO_TEXT = "This component holds no text content to read here."
UNREADABLE = "This component could not be read."

pytestmark = pytest.mark.usefixtures("fake_redis", "registered_site")


def get_locator(block_type: str, block_id: str) -> str:
    return f"block-v1:Acme+BIO101+2027+type@{block_type}+block@{block_id}"


def get_response(status: int, body: object, delay: float = 0.0, tracker: "InFlight | None" = None) -> AsyncMock:
    """An aiohttp response answering ``status`` with ``body`` as JSON, after ``delay`` seconds when entered."""
    response = AsyncMock()
    response.status = status
    response.text = AsyncMock(return_value=body if isinstance(body, str) else json.dumps(body))

    async def enter() -> AsyncMock:
        if tracker is not None:
            tracker.start()
        await asyncio.sleep(delay)
        if tracker is not None:
            tracker.end()
        return response

    response.__aenter__.side_effect = enter
    response.__aexit__.return_value = None
    return response


class InFlight:
    """Counts the requests Studio is answering at once, and the most it ever answered at once."""

    def __init__(self) -> None:
        self.now = 0
        self.most = 0

    def start(self) -> None:
        self.now += 1
        self.most = max(self.most, self.now)

    def end(self) -> None:
        self.now -= 1


class FakeStudio:
    """Studio's answers by usage key: a unit and the components it holds.

    Attributes:
        components: Each component's usage key, type, title and the answer Studio gives for it.
        requested: The usage key of every block read, in the order the reads were asked for.
    """

    def __init__(self, components: Sequence[tuple[str, str, str, object]], delay: float = 0.0) -> None:
        self.components = components
        self.delay = delay
        self.in_flight = InFlight()
        self.requested: list[str] = []
        self.closed = False
        self.close = AsyncMock()

    def request(self, method: str, url: str, **kwargs: Any) -> AsyncMock:
        """Answer the read of the unit, of its children, or of one of its components."""
        assert str(method) == "GET", (method, url)
        if url.endswith("/children"):
            listed = [{"block_id": key, "block_type": kind, "name": name} for key, kind, name, _ in self.components]
            return get_response(200, {"children": listed})
        locator = unquote(url.rsplit("/", 1)[-1])
        self.requested.append(locator)
        if locator in (UNIT, SUBSECTION):
            return get_response(200, {"id": locator, "display_name": "Glycolysis", "has_children": True})
        answer = next(body for key, _kind, _name, body in self.components if key == locator)
        if isinstance(answer, int):
            return get_response(answer, "boom", self.delay, self.in_flight)
        return get_response(200, answer, self.delay, self.in_flight)


async def read(locator: str, studio: FakeStudio | MagicMock) -> dict[str, Any]:
    with patch("sparkth.lib.http.ClientSession", return_value=studio):
        result = await openedx_get_block_contentstore(BlockContentArgs(course_id=COURSE_KEY, locator=locator))
    response: dict[str, Any] = result["response"]
    return response


def get_component(block_id: str, data: object, block_type: str = "html") -> tuple[str, str, str, object]:
    locator = get_locator(block_type, block_id)
    return (locator, block_type, block_id.title(), {"id": locator, "data": data})


async def test_a_unit_read_returns_each_components_content() -> None:
    await open_studio_session(get_context())
    html = get_component("intro", "<p>Cells make ATP.</p>")
    problem = get_component("quiz", "<problem><p>Q?</p></problem>", "problem")

    response = await read(UNIT, FakeStudio([html, problem]))

    assert response["display_name"] == "Glycolysis"
    assert response["children"] == [
        {"locator": html[0], "type": "html", "display_name": "Intro", "content": "<p>Cells make ATP.</p>"},
        {
            "locator": problem[0],
            "type": "problem",
            "display_name": "Quiz",
            "content": "<problem><p>Q?</p></problem>",
        },
    ]


async def test_a_long_component_is_cut_with_a_marker() -> None:
    await open_studio_session(get_context())
    long_text = "x" * (STUDIO_COMPONENT_CONTENT_MAX_CHARS + 500)

    [child] = (await read(UNIT, FakeStudio([get_component("long", long_text)])))["children"]

    assert child["content"] == f"{'x' * STUDIO_COMPONENT_CONTENT_MAX_CHARS}\n{CUT_MARKER}"


async def test_content_stops_once_the_unit_holds_enough_and_later_components_say_so() -> None:
    await open_studio_session(get_context())
    size = STUDIO_COMPONENT_CONTENT_MAX_CHARS - 100
    components = [get_component(f"part{number}", "y" * size) for number in range(10)]
    fitting = STUDIO_UNIT_CONTENT_MAX_CHARS // size

    children = (await read(UNIT, FakeStudio(components)))["children"]

    assert [len(child.get("content", "")) for child in children[:fitting]] == [size] * fitting
    for child in children[fitting:]:
        assert "content" not in child
        assert child["content_note"] == LEFT_OUT
    assert [child["locator"] for child in children] == [component[0] for component in components]


@pytest.mark.parametrize("data", ["", None, {"activity": "mcq"}], ids=["empty", "none", "not-text"])
async def test_a_component_without_text_content_carries_a_note_and_the_read_succeeds(data: object) -> None:
    await open_studio_session(get_context())
    activity = get_component("activity", data, "pxc")
    html = get_component("intro", "<p>Hi</p>")

    children = (await read(UNIT, FakeStudio([activity, html])))["children"]

    assert children[0] == {"locator": activity[0], "type": "pxc", "display_name": "Activity", "content_note": NO_TEXT}
    assert children[1]["content"] == "<p>Hi</p>"


async def test_a_component_studio_fails_to_read_carries_a_note_and_the_read_succeeds() -> None:
    await open_studio_session(get_context())
    broken = (get_locator("html", "broken"), "html", "Broken", 500)
    html = get_component("intro", "<p>Hi</p>")

    children = (await read(UNIT, FakeStudio([broken, html])))["children"]

    assert children[0] == {"locator": broken[0], "type": "html", "display_name": "Broken", "content_note": UNREADABLE}
    assert children[1]["content"] == "<p>Hi</p>"


async def test_components_are_read_a_few_at_a_time() -> None:
    await open_studio_session(get_context())
    components = [get_component(f"part{number}", "<p>Hi</p>") for number in range(9)]
    studio = FakeStudio(components, delay=0.01)

    children = await read(UNIT, studio)

    assert len(children["children"]) == 9
    assert 1 < studio.in_flight.most <= STUDIO_CONTENT_READS_AT_ONCE


async def test_a_subsection_read_lists_its_blocks_without_reading_them() -> None:
    await open_studio_session(get_context())
    units: list[tuple[str, str, str, object]] = [
        (get_locator("vertical", f"u{number}"), "vertical", f"Unit {number}", {}) for number in range(3)
    ]
    studio = FakeStudio(units)

    children = (await read(SUBSECTION, studio))["children"]

    assert children == [
        {"locator": locator, "type": "vertical", "display_name": name} for locator, _kind, name, _ in units
    ]
    assert studio.requested == [SUBSECTION]
