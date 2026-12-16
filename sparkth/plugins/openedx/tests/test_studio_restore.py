"""Tests for undoing and reviewing a reply's changes to blocks that existed before it, from a Studio session.

Compose is driven through its REST routes only, as Studio drives it. The reply's tools run for real
against a stand-in for Studio that keeps the course's blocks.
"""

from collections.abc import Awaitable, Callable
from functools import partial
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from httpx import AsyncClient
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.plugins.openedx.schemas import ReorderOutlineArgs, ReorderUnitArgs, UpdateXBlockPayload, XBlockPayload
from sparkth.plugins.openedx.tests.fake_studio import FakeBlock, FakeStudio
from sparkth.plugins.openedx.tests.studio_helpers import (
    AUTHOR_ID,
    COMPLETE_TURN,
    CONVERSATIONS_URL,
    COURSE_KEY,
    GET_PROVIDER,
    get_context,
    get_headers,
    get_turn_answer,
    get_turn_body,
    open_session,
    seed_key,
)
from sparkth.plugins.openedx.tests.test_studio_edits import (
    COURSE_BLOCK,
    INTRO,
    OTHER_UNIT,
    QUIZ,
    SECTION,
    SUBSECTION,
    UNIT,
    VIDEO,
    get_course,
)
from sparkth.plugins.openedx.tools import (
    openedx_create_xblock,
    openedx_reorder_outline_children,
    openedx_reorder_unit_components,
    openedx_update_xblock,
)

UNDO_URL = "/api/v1/openedx/studio/changes/undo"
DIFF_URL = "/api/v1/openedx/studio/changes/diff"
CHANGED_SINCE = (
    "This block was changed after this reply, so it was left as it is. "
    "Change it back in Studio if you still want the earlier version."
)
NO_CHANGE = "No change was found for this block in this reply."

# existing_user seeds the default roles and the author's account, user 1.
pytestmark = pytest.mark.usefixtures(
    "existing_user", "fake_redis", "no_real_model", "studio_sessions_on", "finished_turn_tasks", "studio_author"
)

Edit = Callable[[], Awaitable[dict[str, Any]]]


def get_create(parent: str, category: str, display_name: str) -> Edit:
    payload = XBlockPayload(course_id=COURSE_KEY, parent_locator=parent, category=category, display_name=display_name)
    return partial(openedx_create_xblock, payload)


def get_update(locator: str, data: str | None = None, **metadata: Any) -> Edit:
    payload = UpdateXBlockPayload(course_id=COURSE_KEY, locator=locator, data=data, metadata=metadata or None)
    return partial(openedx_update_xblock, payload)


def get_reorder(unit: str, children: list[str]) -> Edit:
    return partial(
        openedx_reorder_unit_components, ReorderUnitArgs(course_id=COURSE_KEY, unit_locator=unit, children=children)
    )


def get_outline_reorder(parent: str, children: list[str]) -> Edit:
    payload = ReorderOutlineArgs(course_id=COURSE_KEY, parent_locator=parent, children=children)
    return partial(openedx_reorder_outline_children, payload)


async def answer_after_editing(edits: list[Edit], *args: Any, **kwargs: Any) -> dict[str, Any]:
    """Stand in for the turn's run with one whose tools make ``edits``, in order."""
    for make in edits:
        result = await make()
        assert "response" in result, result
    return get_turn_answer()


@pytest.fixture
async def key_id(session: AsyncSession) -> int:
    """An AI key of the author."""
    return await seed_key(session, AUTHOR_ID)


async def run_reply(
    client: AsyncClient, studio: FakeStudio, key_id: int, edits: list[Edit], surface: str = "unit"
) -> tuple[dict[str, str], str, int]:
    """Run a turn whose tools make ``edits``; return the session's headers, the conversation and the reply's id."""
    headers = await open_session()
    context = get_context(surface=surface, block_key=UNIT if surface == "unit" else None)
    body = get_turn_body(key_id, context=context)
    with (
        patch("sparkth.lib.http.ClientSession", return_value=studio),
        patch(GET_PROVIDER, MagicMock()),
        patch(COMPLETE_TURN, partial(answer_after_editing, edits)),
    ):
        response = await client.post(CONVERSATIONS_URL, json=body, headers=headers)
    assert response.status_code == 200, response.text
    conversation = str(response.json()["conversation_id"])
    detail = await client.get(f"{CONVERSATIONS_URL}/{conversation}", headers=headers)
    return headers, conversation, int(detail.json()["messages"][-1]["id"])


async def undo(
    client: AsyncClient, studio: FakeStudio, headers: dict[str, str], conversation: str, message: int, *locators: str
) -> Any:
    body = {"conversation_id": conversation, "message_id": message, "locators": list(locators)}
    with patch("sparkth.lib.http.ClientSession", return_value=studio):
        return await client.post(UNDO_URL, json=body, headers=headers)


def get_results(response: Any) -> dict[str, tuple[str, str | None]]:
    assert response.status_code == 200, response.text
    return {result["locator"]: (result["status"], result["detail"]) for result in response.json()["results"]}


class TestRestoringAChangedBlock:
    async def test_a_rewritten_and_renamed_component_gets_its_content_and_title_back(
        self, client: AsyncClient, key_id: int
    ) -> None:
        studio = get_course()
        edits = [get_update(INTRO, "<p>Rewritten.</p>", display_name="Starting point")]
        headers, conversation, message = await run_reply(client, studio, key_id, edits)

        response = await undo(client, studio, headers, conversation, message, INTRO)

        assert get_results(response) == {INTRO: ("undone", None)}
        assert (studio.blocks[INTRO].data, studio.blocks[INTRO].display_name) == ("<p>Cells make ATP.</p>", "Intro")
        [change] = response.json()["change_set"]
        assert (change["action"], change["undone"], change["changed_fields"]) == (
            "updated",
            True,
            ["data", "display_name"],
        )

    async def test_a_problem_gets_its_content_settings_and_markdown_back(
        self, client: AsyncClient, key_id: int
    ) -> None:
        studio = get_course()
        edits = [get_update(QUIZ, "<problem><p>New?</p></problem>", max_attempts=5, showanswer="never")]
        headers, conversation, message = await run_reply(client, studio, key_id, edits)

        response = await undo(client, studio, headers, conversation, message, QUIZ)

        assert get_results(response) == {QUIZ: ("undone", None)}
        quiz = studio.blocks[QUIZ]
        assert quiz.data == "<problem><p>Q?</p></problem>"
        assert quiz.metadata == {"max_attempts": 2, "markdown": "Q?", "markdown_edited": True}
        # Studio answered a weight that was never set, and it is not written back.
        assert all("weight" not in (body.get("metadata") or {}) for body in studio.get_changes(QUIZ))

    async def test_a_block_changed_after_the_reply_is_left_as_it_is(self, client: AsyncClient, key_id: int) -> None:
        studio = get_course()
        headers, conversation, message = await run_reply(client, studio, key_id, [get_update(INTRO, "<p>Mine.</p>")])
        studio.blocks[INTRO].data = "<p>The author's own edit.</p>"
        changes_before_undo = len(studio.get_changes(INTRO))

        response = await undo(client, studio, headers, conversation, message, INTRO)

        assert get_results(response) == {INTRO: ("failed", CHANGED_SINCE)}
        assert studio.blocks[INTRO].data == "<p>The author's own edit.</p>"
        assert len(studio.get_changes(INTRO)) == changes_before_undo

    async def test_a_block_deleted_since_is_already_gone(self, client: AsyncClient, key_id: int) -> None:
        studio = get_course()
        headers, conversation, message = await run_reply(client, studio, key_id, [get_update(INTRO, "<p>Mine.</p>")])
        del studio.blocks[INTRO]
        studio.blocks[UNIT].children.remove(INTRO)

        response = await undo(client, studio, headers, conversation, message, INTRO)

        assert get_results(response) == {INTRO: ("already_gone", None)}
        assert response.json()["change_set"][0]["undone"] is False

    async def test_a_block_put_back_already_says_so(self, client: AsyncClient, key_id: int) -> None:
        studio = get_course()
        headers, conversation, message = await run_reply(client, studio, key_id, [get_update(INTRO, "<p>Mine.</p>")])
        await undo(client, studio, headers, conversation, message, INTRO)
        writes = len(studio.get_changes(INTRO))

        response = await undo(client, studio, headers, conversation, message, INTRO)

        assert get_results(response) == {INTRO: ("already_undone", None)}
        assert response.json()["change_set"][0]["undone"] is True
        assert len(studio.get_changes(INTRO)) == writes


class TestRestoringAnOrder:
    async def test_a_component_the_reply_added_after_reordering_does_not_block_the_order(
        self, client: AsyncClient, key_id: int
    ) -> None:
        studio = get_course()
        added = "block-v1:Acme+BIO101+2027+type@html+block@new1"
        edits = [get_reorder(UNIT, [VIDEO, QUIZ, INTRO]), get_create(UNIT, "html", "Summary")]
        headers, conversation, message = await run_reply(client, studio, key_id, edits)

        response = await undo(client, studio, headers, conversation, message, UNIT)

        assert get_results(response) == {UNIT: ("undone", None)}
        assert studio.blocks[UNIT].children == [INTRO, QUIZ, VIDEO, added]

    async def test_a_component_the_reply_added_and_the_author_moved_since_is_a_change(
        self, client: AsyncClient, key_id: int
    ) -> None:
        studio = get_course()
        added = "block-v1:Acme+BIO101+2027+type@html+block@new1"
        edits = [get_reorder(UNIT, [VIDEO, QUIZ, INTRO]), get_create(UNIT, "html", "Summary")]
        headers, conversation, message = await run_reply(client, studio, key_id, edits)
        studio.blocks[UNIT].children = [added, VIDEO, QUIZ, INTRO]

        response = await undo(client, studio, headers, conversation, message, UNIT)

        assert get_results(response) == {UNIT: ("failed", CHANGED_SINCE)}
        assert studio.blocks[UNIT].children == [added, VIDEO, QUIZ, INTRO]

    async def test_a_unit_gets_its_components_back_in_their_order(self, client: AsyncClient, key_id: int) -> None:
        studio = get_course()
        edits = [get_reorder(UNIT, [VIDEO, QUIZ, INTRO])]
        headers, conversation, message = await run_reply(client, studio, key_id, edits)

        response = await undo(client, studio, headers, conversation, message, UNIT)

        assert get_results(response) == {UNIT: ("undone", None)}
        assert studio.blocks[UNIT].children == [INTRO, QUIZ, VIDEO]

    async def test_a_component_the_reply_added_and_undid_first_does_not_block_the_order(
        self, client: AsyncClient, key_id: int
    ) -> None:
        studio = get_course()
        added = "block-v1:Acme+BIO101+2027+type@html+block@new1"
        edits = [get_create(UNIT, "html", "Summary"), get_reorder(UNIT, [added, VIDEO, QUIZ, INTRO])]
        headers, conversation, message = await run_reply(client, studio, key_id, edits)

        first = await undo(client, studio, headers, conversation, message, added)
        then = await undo(client, studio, headers, conversation, message, UNIT)

        assert get_results(first) == {added: ("undone", None)}
        assert get_results(then) == {UNIT: ("undone", None)}
        assert studio.blocks[UNIT].children == [INTRO, QUIZ, VIDEO]

    async def test_a_component_the_reply_added_and_kept_stays_in_the_unit(
        self, client: AsyncClient, key_id: int
    ) -> None:
        studio = get_course()
        added = "block-v1:Acme+BIO101+2027+type@html+block@new1"
        edits = [get_create(UNIT, "html", "Summary"), get_reorder(UNIT, [added, VIDEO, QUIZ, INTRO])]
        headers, conversation, message = await run_reply(client, studio, key_id, edits)

        response = await undo(client, studio, headers, conversation, message, UNIT)

        assert get_results(response) == {UNIT: ("undone", None)}
        assert studio.blocks[UNIT].children == [INTRO, QUIZ, VIDEO, added]

    async def test_the_added_component_and_the_order_are_undone_together(
        self, client: AsyncClient, key_id: int
    ) -> None:
        studio = get_course()
        added = "block-v1:Acme+BIO101+2027+type@html+block@new1"
        edits = [get_create(UNIT, "html", "Summary"), get_reorder(UNIT, [added, VIDEO, QUIZ, INTRO])]
        headers, conversation, message = await run_reply(client, studio, key_id, edits)

        response = await undo(client, studio, headers, conversation, message, UNIT, added)

        assert get_results(response) == {UNIT: ("undone", None), added: ("undone", None)}
        assert studio.blocks[UNIT].children == [INTRO, QUIZ, VIDEO]


class TestRestoringAnOutlineOrder:
    async def test_a_subsection_gets_its_units_back_in_their_order(self, client: AsyncClient, key_id: int) -> None:
        studio = get_course()
        edits = [get_outline_reorder(SUBSECTION, [OTHER_UNIT, UNIT])]
        headers, conversation, message = await run_reply(client, studio, key_id, edits, surface="outline")

        response = await undo(client, studio, headers, conversation, message, SUBSECTION)

        assert get_results(response) == {SUBSECTION: ("undone", None)}
        assert studio.blocks[SUBSECTION].children == [UNIT, OTHER_UNIT]
        [change] = response.json()["change_set"]
        assert (change["action"], change["changed_fields"], change["undone"]) == ("updated", ["children"], True)

    async def test_a_section_the_reply_put_first_and_kept_goes_back_to_where_it_was(
        self, client: AsyncClient, key_id: int
    ) -> None:
        studio = get_course()
        added = "block-v1:Acme+BIO101+2027+type@chapter+block@new1"
        edits = [get_create(COURSE_BLOCK, "chapter", "Objectives"), get_outline_reorder(COURSE_BLOCK, [added, SECTION])]
        headers, conversation, message = await run_reply(client, studio, key_id, edits, surface="outline")

        response = await undo(client, studio, headers, conversation, message, COURSE_BLOCK)

        assert get_results(response) == {COURSE_BLOCK: ("undone", None)}
        assert studio.blocks[COURSE_BLOCK].children == [SECTION, added]

    async def test_a_section_the_reply_added_after_reordering_stays_at_the_end(
        self, client: AsyncClient, key_id: int
    ) -> None:
        studio = get_course()
        studio.blocks[SECTION].children = [SUBSECTION, "block-v1:Acme+BIO101+2027+type@sequential+block@sub2"]
        second = studio.blocks[SECTION].children[1]
        studio.blocks[second] = FakeBlock("sequential", "Photosynthesis")
        added = "block-v1:Acme+BIO101+2027+type@sequential+block@new1"
        edits = [get_outline_reorder(SECTION, [second, SUBSECTION]), get_create(SECTION, "sequential", "Objectives")]
        headers, conversation, message = await run_reply(client, studio, key_id, edits, surface="outline")

        response = await undo(client, studio, headers, conversation, message, SECTION)

        assert get_results(response) == {SECTION: ("undone", None)}
        assert studio.blocks[SECTION].children == [SUBSECTION, second, added]

    async def test_an_order_the_author_changed_since_is_left_as_it_is(self, client: AsyncClient, key_id: int) -> None:
        studio = get_course()
        edits = [get_outline_reorder(SUBSECTION, [OTHER_UNIT, UNIT])]
        headers, conversation, message = await run_reply(client, studio, key_id, edits, surface="outline")
        studio.blocks[SUBSECTION].children = [UNIT, OTHER_UNIT]
        changes_before_undo = len(studio.get_changes(SUBSECTION))

        response = await undo(client, studio, headers, conversation, message, SUBSECTION)

        assert get_results(response) == {SUBSECTION: ("failed", CHANGED_SINCE)}
        assert len(studio.get_changes(SUBSECTION)) == changes_before_undo

    async def test_a_reordered_subsection_shows_its_units_before_and_now(
        self, client: AsyncClient, key_id: int
    ) -> None:
        studio = get_course()
        edits = [get_outline_reorder(SUBSECTION, [OTHER_UNIT, UNIT])]
        headers, conversation, message = await run_reply(client, studio, key_id, edits, surface="outline")

        with patch("sparkth.lib.http.ClientSession", return_value=studio):
            response = await client.get(
                DIFF_URL,
                params={"conversation_id": conversation, "message_id": message, "locator": SUBSECTION},
                headers=headers,
            )

        assert response.status_code == 200, response.text
        body = response.json()
        assert [child["locator"] for child in body["before"]["children"]] == [UNIT, OTHER_UNIT]
        assert [child["locator"] for child in body["after"]["children"]] == [OTHER_UNIT, UNIT]


class TestReviewingAChange:
    async def get_diff(self, client: AsyncClient, headers: dict[str, str], studio: FakeStudio, **params: Any) -> Any:
        with patch("sparkth.lib.http.ClientSession", return_value=studio):
            return await client.get(DIFF_URL, params=params, headers=headers)

    async def test_a_changed_component_shows_the_changed_fields_before_and_now(
        self, client: AsyncClient, key_id: int
    ) -> None:
        studio = get_course()
        edits = [get_update(QUIZ, "<problem><p>New?</p></problem>", max_attempts=5)]
        headers, conversation, message = await run_reply(client, studio, key_id, edits)

        response = await self.get_diff(
            client, headers, studio, conversation_id=conversation, message_id=message, locator=QUIZ
        )

        assert response.status_code == 200, response.text
        assert response.json() == {
            "locator": QUIZ,
            "block_type": "problem",
            "changed_fields": ["data", "max_attempts"],
            "before": {
                "display_name": "Quiz",
                "data": "<problem><p>Q?</p></problem>",
                "settings": {"max_attempts": 2},
                "children": None,
            },
            "after": {
                "display_name": "Quiz",
                "data": "<problem><p>New?</p></problem>",
                "settings": {"max_attempts": 5},
                "children": None,
            },
        }

    async def test_a_reordered_unit_shows_its_components_before_and_now(self, client: AsyncClient, key_id: int) -> None:
        studio = get_course()
        headers, conversation, message = await run_reply(
            client, studio, key_id, [get_reorder(UNIT, [QUIZ, INTRO, VIDEO])]
        )

        response = await self.get_diff(
            client, headers, studio, conversation_id=conversation, message_id=message, locator=UNIT
        )

        body = response.json()
        assert [child["locator"] for child in body["before"]["children"]] == [INTRO, QUIZ, VIDEO]
        assert body["after"]["children"][0] == {"locator": QUIZ, "type": "problem", "display_name": "Quiz"}
        assert (body["before"]["data"], body["after"]["settings"]) == (None, {})

    async def test_a_block_deleted_since_shows_nothing_now(self, client: AsyncClient, key_id: int) -> None:
        studio = get_course()
        headers, conversation, message = await run_reply(client, studio, key_id, [get_update(INTRO, "<p>Mine.</p>")])
        del studio.blocks[INTRO]
        studio.blocks[UNIT].children.remove(INTRO)

        response = await self.get_diff(
            client, headers, studio, conversation_id=conversation, message_id=message, locator=INTRO
        )

        assert response.status_code == 200
        assert response.json()["after"] is None

    async def test_a_block_the_reply_did_not_change_has_no_review(self, client: AsyncClient, key_id: int) -> None:
        studio = get_course()
        edits = [get_create(UNIT, "html", "Summary"), get_update(INTRO, "<p>Mine.</p>")]
        headers, conversation, message = await run_reply(client, studio, key_id, edits)
        added = "block-v1:Acme+BIO101+2027+type@html+block@new1"

        for locator in (added, OTHER_UNIT):
            response = await self.get_diff(
                client, headers, studio, conversation_id=conversation, message_id=message, locator=locator
            )
            assert response.status_code == 404
            assert response.json() == {"detail": NO_CHANGE}

    async def test_a_plain_login_has_no_review(self, client: AsyncClient, key_id: int) -> None:
        studio = get_course()
        _headers, conversation, message = await run_reply(client, studio, key_id, [get_update(INTRO, "<p>Mine.</p>")])

        response = await self.get_diff(
            client, get_headers(None), studio, conversation_id=conversation, message_id=message, locator=INTRO
        )

        assert response.status_code == 403
        assert response.json() == {"detail": "Changes can only be reviewed from Open edX Studio."}
