"""Tests for the html an html component is written with: markup that arrives entity-escaped is restored."""

import json
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from sparkth.plugins.openedx.enums import Component
from sparkth.plugins.openedx.schemas import ProblemOrHtmlArgs, UpdateXBlockPayload
from sparkth.plugins.openedx.tests.conftest import http_response, http_session
from sparkth.plugins.openedx.tools import openedx_create_problem_or_html, openedx_update_xblock

COURSE = "course-v1:Org+101+2024"
UNIT = "block-v1:Org+101+2024+type@vertical+block@u1"
HTML_BLOCK = "block-v1:Org+101+2024+type@html+block@h1"
PROBLEM_BLOCK = "block-v1:Org+101+2024+type@problem+block@p1"
ESCAPED = "&lt;p&gt;Cells make &lt;strong&gt;ATP&lt;/strong&gt; &amp;amp; heat.&lt;/p&gt;"
RESTORED = "<p>Cells make <strong>ATP</strong> &amp; heat.</p>"

pytestmark = pytest.mark.usefixtures("stored_config", "fake_redis")


def get_studio(*responses: Any) -> MagicMock:
    """A session that grants a token, then answers the tools' requests with ``responses`` in order."""
    return http_session('{"access_token": "granted"}', *responses)


def get_written_data(http: MagicMock) -> Any:
    """The ``data`` of the content change the tool sent to Studio."""
    return http.request.call_args.kwargs["json"]["data"]


async def create_component(kind: Component, data: str) -> Any:
    """Create a component with ``data`` and return the content Studio was sent."""
    http = get_studio(http_response(200, json.dumps({"locator": HTML_BLOCK})), http_response(200, "{}"))
    payload = ProblemOrHtmlArgs(course_id=COURSE, unit_locator=UNIT, kind=kind, data=data)
    with patch("sparkth.lib.http.ClientSession", return_value=http):
        result = await openedx_create_problem_or_html(payload)
    assert "response" in result
    return get_written_data(http)


async def update_block(locator: str, data: str) -> Any:
    """Update a block with ``data`` and return the content Studio was sent."""
    http = get_studio(http_response(200, "{}"))
    with patch("sparkth.lib.http.ClientSession", return_value=http):
        result = await openedx_update_xblock(UpdateXBlockPayload(course_id=COURSE, locator=locator, data=data))
    assert "response" in result
    return get_written_data(http)


async def test_an_html_component_created_with_escaped_markup_gets_real_markup() -> None:
    assert await create_component(Component.HTML, ESCAPED) == RESTORED


async def test_an_html_block_updated_with_escaped_markup_gets_real_markup() -> None:
    assert await update_block(HTML_BLOCK, ESCAPED) == RESTORED


@pytest.mark.parametrize(
    "content",
    [
        "<p>Use &lt;p&gt; for a paragraph.</p>",
        "Use &lt;p&gt; for a paragraph.",
        "Fish &amp; chips, 3 &lt; 5 and 7 &gt; 2.",
        "Plain words with no markup at all.",
        "&lt;p&gt;A tag that is never closed",
        "",
    ],
    ids=["real-markup", "escaped-tag-inside-text", "escaped-signs", "plain-text", "not-markup-to-its-end", "empty"],
)
async def test_html_that_did_not_arrive_as_escaped_markup_is_written_as_it_is(content: str) -> None:
    assert await create_component(Component.HTML, content) == content
    assert await update_block(HTML_BLOCK, content) == content


async def test_a_problem_is_written_as_it_is_even_when_escaped() -> None:
    escaped_olx = "&lt;problem&gt;&lt;p&gt;Q?&lt;/p&gt;&lt;/problem&gt;"

    assert await create_component(Component.PROBLEM, escaped_olx) == escaped_olx
    assert await update_block(PROBLEM_BLOCK, escaped_olx) == escaped_olx
