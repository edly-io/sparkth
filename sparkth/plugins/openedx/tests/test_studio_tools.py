"""Tests for the Open edX tools in a Studio session: the forwarded author token, and what a turn may touch."""

import gc
import json
import re
from collections.abc import Iterator
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.auth import bind_current_user_id, bind_token_claims
from sparkth.lib.content.hooks import ContentBlock, ContentContributor, register_content_contributor
from sparkth.lib.exceptions import AuthenticationError
from sparkth.lib.models import User
from sparkth.lib.plugins import SparkthPlugin
from sparkth.plugins.compose.lib.studio import StudioTurn, StudioTurnContext, bind_studio_turn
from sparkth.plugins.openedx.enums import Component
from sparkth.plugins.openedx.exceptions import StudioToolRefused
from sparkth.plugins.openedx.models import OpenEdxIdentity
from sparkth.plugins.openedx.schemas import (
    AddPluginContentArgs,
    BlockContentArgs,
    CourseTreeRequest,
    CreateCourseArgs,
    ListCourseRunsArgs,
    ProblemOrHtmlArgs,
    PublishContentArgs,
    UpdateXBlockPayload,
    XBlockPayload,
)
from sparkth.plugins.openedx.studio.access import CourseAccess
from sparkth.plugins.openedx.studio.cache import (
    get_author_token_or_none,
    get_cached_course_access_or_none,
    store_author_token,
    store_course_access,
)
from sparkth.plugins.openedx.tests.conftest import http_response
from sparkth.plugins.openedx.tests.studio_helpers import (
    COURSE_KEY,
    SITE_ID,
    generate_signing_key,
    get_access_body,
    get_site,
)
from sparkth.plugins.openedx.tools import (
    openedx_add_plugin_content,
    openedx_check_settings,
    openedx_create_course_run,
    openedx_create_problem_or_html,
    openedx_create_xblock,
    openedx_get_block_contentstore,
    openedx_get_course_tree_raw,
    openedx_list_content_contributors,
    openedx_list_course_runs,
    openedx_publish_content,
    openedx_update_xblock,
)

USER_ID = 1
AUTHOR_TOKEN = "author-jwt"
LMS = "https://lms.acme.example"
STUDIO = "https://studio.acme.example"
UNIT = "block-v1:Acme+BIO101+2027+type@vertical+block@unit1"
OTHER_UNIT = "block-v1:Acme+BIO101+2027+type@vertical+block@unit2"
SUBSECTION = "block-v1:Acme+BIO101+2027+type@sequential+block@sub1"
EXISTING_HTML = "block-v1:Acme+BIO101+2027+type@html+block@old"
NEW_HTML = "block-v1:Acme+BIO101+2027+type@html+block@new"
OTHER_COURSE = "course-v1:Acme+CHEM200+2027"
OTHER_COURSE_UNIT = "block-v1:Acme+CHEM200+2027+type@vertical+block@unit9"

COURSE_ROOT = "block-v1:Acme+BIO101+2027+type@course+block@course"
# Studio's draft outline of a course that holds nothing yet.
EMPTY_OUTLINE = json.dumps({"course_structure": {"id": COURSE_ROOT, "category": "course", "display_name": "Biology"}})

pytestmark = pytest.mark.usefixtures("fake_redis")


@pytest.fixture(autouse=True)
async def registered_site(session: AsyncSession) -> None:
    """A registered site, and user 1 linked to the site's author 42."""
    session.add(User(id=USER_ID, name="Author One", username="author1", email="author1@example.com"))
    session.add(get_site(generate_signing_key()))
    await session.commit()
    session.add(OpenEdxIdentity(site_id=SITE_ID, lms_user_id=42, user_id=USER_ID, lms_username="author1"))
    await session.commit()


def get_context(surface: str = "unit", block_key: str | None = UNIT, **changes: Any) -> StudioTurnContext:
    body = {"site_id": SITE_ID, "course_key": COURSE_KEY, "surface": surface, "block_key": block_key, **changes}
    return StudioTurnContext.model_validate(body)


async def open_studio_session(
    context: StudioTurnContext | None = None,
    *,
    with_token: bool = True,
    with_access: bool = True,
    **access_overrides: Any,
) -> StudioTurn | None:
    """Make the calling test run as a Studio session of user 1, with ``context`` as the turn's when given.

    Called from the test's own body: a binding made in a fixture never reaches the test's task.
    """
    bind_current_user_id(USER_ID)
    bind_token_claims({"sub": "author1", "oe_site": SITE_ID})
    if with_token:
        await store_author_token(AUTHOR_TOKEN, USER_ID, SITE_ID, 3000)
    if with_access:
        access = CourseAccess.model_validate(get_access_body(**access_overrides))
        await store_course_access(access, USER_ID, SITE_ID)
    if context is None:
        return None
    turn = StudioTurn(context)
    bind_studio_turn(turn)
    return turn


def get_studio_http(*responses: AsyncMock) -> MagicMock:
    """A session whose requests answer ``responses`` in order, and that fails a test asking for a token grant."""
    http = MagicMock()
    http.request.side_effect = list(responses)
    http.post.side_effect = AssertionError("A Studio session must never grant a token")
    http.closed = False
    http.close = AsyncMock()
    return http


def get_requests(http: MagicMock) -> list[tuple[str, str]]:
    """The method and URL of every request ``http`` got, in order."""
    return [(str(call.args[0]), str(call.args[1])) for call in http.request.call_args_list]


def get_error(result: dict[str, Any]) -> str:
    return str(result["error"]["message"])


class TestTheForwardedAuthorToken:
    async def test_a_tool_calls_the_sites_urls_with_the_authors_cached_token(self) -> None:
        await open_studio_session(get_context())
        http = get_studio_http(http_response(200, EMPTY_OUTLINE))

        with (
            patch("sparkth.lib.http.ClientSession", return_value=http),
            patch("sparkth.plugins.openedx.tools.load_plugin_config", AsyncMock()) as load_config,
        ):
            result = await openedx_get_course_tree_raw(CourseTreeRequest(course_id=COURSE_KEY))

        assert result["response"]["outline"]["locator"] == COURSE_ROOT
        assert get_requests(http) == [("GET", f"{STUDIO}/api/contentstore/v1/course_index/{COURSE_KEY}")]
        assert http.request.call_args.kwargs["headers"]["Authorization"] == f"Jwt {AUTHOR_TOKEN}"
        load_config.assert_not_awaited()

    async def test_a_session_without_a_cached_token_is_expired_and_never_uses_stored_settings(self) -> None:
        await open_studio_session(get_context(), with_token=False)

        with patch("sparkth.plugins.openedx.tools.load_plugin_config", AsyncMock()) as load_config:
            with pytest.raises(AuthenticationError) as raised:
                await openedx_get_course_tree_raw(CourseTreeRequest(course_id=COURSE_KEY))

        assert raised.value.status_code == 401
        assert str(raised.value) == "Your Studio session has expired. Send your message again."
        load_config.assert_not_awaited()

    async def test_a_token_open_edx_rejects_ends_the_session_without_a_retry(self) -> None:
        await open_studio_session(get_context())
        http = get_studio_http(http_response(401, "expired"))

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            result = await openedx_get_course_tree_raw(CourseTreeRequest(course_id=COURSE_KEY))

        assert result["error"]["status_code"] == 401
        assert "Your Studio session has expired. Send your message again." in get_error(result)
        assert http.request.call_count == 1
        assert await get_author_token_or_none(USER_ID, SITE_ID) is None

    async def test_the_settings_check_returns_the_authors_open_edx_account(self) -> None:
        await open_studio_session()
        http = get_studio_http(http_response(200, '{"username": "author1"}'))

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            result = await openedx_check_settings()

        assert result == {"response": {"username": "author1"}}
        assert get_requests(http) == [("GET", f"{LMS}/api/user/v1/me")]

    async def test_a_disabled_site_refuses_its_sessions_tools(self, session: AsyncSession) -> None:
        await open_studio_session(get_context())
        site = get_site(generate_signing_key(), enabled=False)
        await session.merge(site)
        await session.commit()

        with pytest.raises(StudioToolRefused, match="Compose is not available for this Open edX site"):
            await openedx_get_course_tree_raw(CourseTreeRequest(course_id=COURSE_KEY))


class TestTheCourseInScope:
    async def test_a_turn_without_a_context_has_no_course_to_work_in(self) -> None:
        await open_studio_session()

        with pytest.raises(StudioToolRefused, match="No course is open"):
            await openedx_get_course_tree_raw(CourseTreeRequest(course_id=COURSE_KEY))

    async def test_another_course_than_the_turns_is_refused(self) -> None:
        await open_studio_session(get_context())

        with pytest.raises(
            StudioToolRefused, match=re.escape(f"only in the course that is open in Studio, {COURSE_KEY}")
        ):
            await openedx_get_course_tree_raw(CourseTreeRequest(course_id=OTHER_COURSE))

    async def test_a_block_of_another_course_is_refused(self) -> None:
        await open_studio_session(get_context())

        with pytest.raises(StudioToolRefused, match="does not belong to the course that is open"):
            await openedx_get_block_contentstore(BlockContentArgs(course_id=COURSE_KEY, locator=OTHER_COURSE_UNIT))

    async def test_a_cached_access_answer_is_not_asked_for_again(self) -> None:
        await open_studio_session(get_context())
        http = get_studio_http(http_response(200, '{"id": "x"}'))

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            result = await openedx_get_block_contentstore(BlockContentArgs(course_id=COURSE_KEY, locator=EXISTING_HTML))

        assert result == {"response": {"id": "x"}}
        assert len(get_requests(http)) == 1

    async def test_an_expired_access_answer_is_asked_for_again_with_the_authors_token_and_cached(self) -> None:
        await open_studio_session(get_context(), with_access=False)
        http = get_studio_http(http_response(200, json.dumps(get_access_body())), http_response(200, EMPTY_OUTLINE))

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            result = await openedx_get_course_tree_raw(CourseTreeRequest(course_id=COURSE_KEY))

        assert result["response"]["outline"]["locator"] == COURSE_ROOT
        assert get_requests(http)[0] == ("GET", f"{STUDIO}/api/sparkth/v1/courses/{COURSE_KEY}/access")
        assert http.request.call_args_list[0].kwargs["headers"]["Authorization"] == f"Jwt {AUTHOR_TOKEN}"
        cached = await get_cached_course_access_or_none(USER_ID, SITE_ID, COURSE_KEY)
        assert cached is not None and cached.can_write

    @pytest.mark.parametrize(
        ("status", "overrides", "message"),
        [
            (403, {}, "You need edit access to this course"),
            (200, {"can_write": False}, "You need edit access to this course"),
            (200, {"enabled": False}, "Compose is switched off for this course"),
            (200, {"settings": {"enabled": False}}, "Compose is switched off for this course"),
            (200, {"lms_user_id": 99}, "Studio could not confirm your access to this course"),
            (500, {}, "Studio could not confirm your access to this course"),
        ],
        ids=["studio-refuses", "read-only", "compose-off", "course-switch-off", "another-user", "studio-down"],
    )
    async def test_an_author_who_lost_access_is_refused_and_nothing_is_cached(
        self, status: int, overrides: dict[str, Any], message: str
    ) -> None:
        await open_studio_session(get_context(), with_access=False)
        http = get_studio_http(http_response(status, json.dumps(get_access_body(**overrides))))

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            with pytest.raises(StudioToolRefused, match=message):
                await openedx_get_course_tree_raw(CourseTreeRequest(course_id=COURSE_KEY))

        assert len(get_requests(http)) == 1
        assert await get_cached_course_access_or_none(USER_ID, SITE_ID, COURSE_KEY) is None


def get_outline_node(locator: str, category: str, name: str, *children: dict[str, Any], **extra: Any) -> dict[str, Any]:
    """A block as Studio's outline lists it, with the many fields the tools leave out."""
    node: dict[str, Any] = {
        "id": locator,
        "display_name": name,
        "category": category,
        "has_children": True,
        "has_changes": False,
        "published": True,
        "studio_url": "/course/x",
        "user_partitions": [{"id": 50}],
        **extra,
    }
    if children:
        node["child_info"] = {"category": children[0]["category"], "children": list(children)}
    return node


class TestReadingTheDraftCourse:
    async def test_the_course_tree_is_studios_draft_outline_down_to_units(self) -> None:
        await open_studio_session(get_context())
        unit = get_outline_node(UNIT, "vertical", "Glycolysis", has_changes=True, published=False)
        subsection = get_outline_node(SUBSECTION, "sequential", "Respiration", unit)
        section = get_outline_node("block-v1:Acme+BIO101+2027+type@chapter+block@s0", "chapter", "Week 1", subsection)
        course = get_outline_node("block-v1:Acme+BIO101+2027+type@course+block@course", "course", "Biology", section)
        http = get_studio_http(http_response(200, json.dumps({"course_structure": course, "language_code": "en"})))

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            result = await openedx_get_course_tree_raw(CourseTreeRequest(course_id=COURSE_KEY))

        assert get_requests(http) == [("GET", f"{STUDIO}/api/contentstore/v1/course_index/{COURSE_KEY}")]
        outline = result["response"]["outline"]
        assert (outline["locator"], outline["type"], outline["display_name"]) == (course["id"], "course", "Biology")
        found_unit = outline["children"][0]["children"][0]["children"][0]
        assert found_unit == {
            "locator": UNIT,
            "type": "vertical",
            "display_name": "Glycolysis",
            "has_unpublished_changes": True,
            "children": [],
        }
        assert "openedx_get_block_contentstore" in result["response"]["note"]

    async def test_an_outline_studio_answers_in_another_shape_is_an_error(self) -> None:
        await open_studio_session(get_context())
        http = get_studio_http(http_response(200, json.dumps({"language_code": "en"})))

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            result = await openedx_get_course_tree_raw(CourseTreeRequest(course_id=COURSE_KEY))

        assert "error" in result

    async def test_reading_a_subsection_lists_its_draft_units_without_their_content(self) -> None:
        await open_studio_session(get_context())
        listed = {
            "children": [
                {"block_id": UNIT, "block_type": "vertical", "name": "Intro", "user_partitions": [{"id": 50}]},
                {"block_id": OTHER_UNIT, "block_type": "vertical", "name": "Summary", "render_error": ""},
            ],
            "is_published": False,
        }
        block = {"id": SUBSECTION, "display_name": "Glycolysis", "category": "sequential", "has_children": True}
        http = get_studio_http(http_response(200, json.dumps(block)), http_response(200, json.dumps(listed)))

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            result = await openedx_get_block_contentstore(BlockContentArgs(course_id=COURSE_KEY, locator=SUBSECTION))

        assert [url for _method, url in get_requests(http)][1].endswith("/children")
        assert f"{STUDIO}/api/contentstore/v1/container/" in get_requests(http)[1][1]
        assert result["response"]["children"] == [
            {"locator": UNIT, "type": "vertical", "display_name": "Intro"},
            {"locator": OTHER_UNIT, "type": "vertical", "display_name": "Summary"},
        ]
        assert len(get_requests(http)) == 2

    async def test_reading_a_component_asks_for_no_children(self) -> None:
        await open_studio_session(get_context())
        block = {"id": EXISTING_HTML, "category": "html", "has_children": False, "data": "<p>Hi</p>"}
        http = get_studio_http(http_response(200, json.dumps(block)))

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            result = await openedx_get_block_contentstore(BlockContentArgs(course_id=COURSE_KEY, locator=EXISTING_HTML))

        assert result == {"response": block}
        assert len(get_requests(http)) == 1

    async def test_a_unit_whose_components_studio_cannot_list_is_an_error(self) -> None:
        await open_studio_session(get_context())
        unit = {"id": UNIT, "category": "vertical", "has_children": True}
        http = get_studio_http(http_response(200, json.dumps(unit)), http_response(500, "boom"))

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            result = await openedx_get_block_contentstore(BlockContentArgs(course_id=COURSE_KEY, locator=UNIT))

        assert result["error"]["status_code"] == 500


class TestWhatAStudioSessionNeverDoes:
    async def test_publishing_is_refused(self) -> None:
        await open_studio_session(get_context())

        with pytest.raises(StudioToolRefused, match="Compose never publishes"):
            await openedx_publish_content(PublishContentArgs(course_id=COURSE_KEY, locator=UNIT))

    async def test_creating_a_course_is_refused(self) -> None:
        await open_studio_session(get_context())
        payload = CreateCourseArgs(org="Acme", number="X1", run="2027", title="New", pacing_type="self_paced")

        with pytest.raises(StudioToolRefused, match="only in the course that is open in Studio"):
            await openedx_create_course_run(payload)

    async def test_listing_courses_is_refused(self) -> None:
        await open_studio_session(get_context())

        with pytest.raises(StudioToolRefused, match="only in the course that is open in Studio"):
            await openedx_list_course_runs(ListCourseRunsArgs())

    async def test_listing_the_content_contributors_needs_no_open_edx_call(self) -> None:
        await open_studio_session(get_context(), with_token=False)

        result = await openedx_list_content_contributors()

        assert "contributors" in result["response"]


class TestWritesAreLimitedToTheOpenUnit:
    @pytest.mark.parametrize("category", ["chapter", "sequential", "vertical", "course"])
    async def test_creating_a_section_subsection_or_unit_is_refused(self, category: str) -> None:
        await open_studio_session(get_context())
        payload = XBlockPayload(course_id=COURSE_KEY, parent_locator=UNIT, category=category, display_name="New")

        with pytest.raises(StudioToolRefused, match="can only add components to the unit that is open"):
            await openedx_create_xblock(payload)

    async def test_creating_a_component_under_another_parent_is_refused(self) -> None:
        await open_studio_session(get_context())
        payload = XBlockPayload(course_id=COURSE_KEY, parent_locator=OTHER_UNIT, category="html", display_name="New")

        with pytest.raises(
            StudioToolRefused, match=re.escape(f"can only add components to the unit that is open, {UNIT}")
        ):
            await openedx_create_xblock(payload)

    @pytest.mark.parametrize("block_key", [None, SUBSECTION], ids=["no-block", "open-block-is-not-a-unit"])
    async def test_nothing_is_created_from_a_unit_page_unless_a_unit_is_open(self, block_key: str | None) -> None:
        await open_studio_session(get_context("unit", block_key))
        payload = ProblemOrHtmlArgs(course_id=COURSE_KEY, unit_locator=block_key or UNIT, kind=Component.HTML)

        with pytest.raises(StudioToolRefused, match="Open a unit in Studio"):
            await openedx_create_problem_or_html(payload)

    @pytest.mark.parametrize("block_key", [None, UNIT], ids=["no-block", "with-a-unit"])
    async def test_nothing_is_created_or_changed_from_the_settings_page(self, block_key: str | None) -> None:
        await open_studio_session(get_context("settings", block_key))
        create = ProblemOrHtmlArgs(course_id=COURSE_KEY, unit_locator=UNIT, kind=Component.HTML)
        update = UpdateXBlockPayload(course_id=COURSE_KEY, locator=EXISTING_HTML, data="<p>Changed</p>")

        with pytest.raises(StudioToolRefused, match="From this page Compose cannot create or change"):
            await openedx_create_problem_or_html(create)
        with pytest.raises(StudioToolRefused, match="From this page Compose cannot create or change"):
            await openedx_update_xblock(update)

    async def test_a_component_is_created_in_the_open_unit_and_listed_as_a_change(self) -> None:
        turn = await open_studio_session(get_context())
        http = get_studio_http(http_response(200, json.dumps({"locator": NEW_HTML})))
        payload = XBlockPayload(course_id=COURSE_KEY, parent_locator=UNIT, category="html", display_name="Intro")

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            result = await openedx_create_xblock(payload)

        assert result == {"response": {"locator": NEW_HTML}}
        assert get_requests(http) == [("POST", f"{STUDIO}/api/contentstore/v0/xblock/{COURSE_KEY}")]
        assert turn is not None
        assert [change.model_dump(mode="json") for change in turn.changes] == [
            {
                "action": "created",
                "locator": NEW_HTML,
                "block_type": "html",
                "display_name": "Intro",
                "parent_locator": UNIT,
                "course_key": COURSE_KEY,
                "undone": False,
                "changed_fields": None,
            }
        ]

    async def test_a_create_answer_that_names_no_block_fails_the_call(self) -> None:
        """Studio may have created a block Sparkth cannot list, so the agent must not report success."""
        turn = await open_studio_session(get_context())
        http = get_studio_http(http_response(200, json.dumps({"courseKey": COURSE_KEY})))
        payload = XBlockPayload(course_id=COURSE_KEY, parent_locator=UNIT, category="html", display_name="Intro")

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            result = await openedx_create_xblock(payload)

        assert result["error"]["status_code"] == 500
        assert "Studio did not say which block it created" in get_error(result)
        assert turn is not None and turn.changes == []

    async def test_a_component_and_its_content_are_one_created_change(self) -> None:
        turn = await open_studio_session(get_context())
        http = get_studio_http(http_response(200, json.dumps({"locator": NEW_HTML})), http_response(200, "{}"))
        payload = ProblemOrHtmlArgs(
            course_id=COURSE_KEY,
            unit_locator=UNIT,
            kind=Component.HTML,
            data="<p>Hello</p>",
            metadata={"display_name": "Net ATP yield"},
        )

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            result = await openedx_create_problem_or_html(payload)

        assert result["response"]["locator"] == NEW_HTML
        assert [method for method, _url in get_requests(http)] == ["POST", "PATCH"]
        assert turn is not None
        assert [(change.action, change.locator, change.display_name) for change in turn.changes] == [
            ("created", NEW_HTML, "Net ATP yield")
        ]

    async def test_a_block_created_before_its_content_failed_is_still_listed(self) -> None:
        turn = await open_studio_session(get_context())
        http = get_studio_http(http_response(200, json.dumps({"locator": NEW_HTML})), http_response(500, "boom"))
        payload = ProblemOrHtmlArgs(course_id=COURSE_KEY, unit_locator=UNIT, kind=Component.HTML, data="<p>Hello</p>")

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            result = await openedx_create_problem_or_html(payload)

        assert result["error"]["status_code"] == 500
        assert turn is not None
        assert [change.locator for change in turn.changes] == [NEW_HTML]

    async def test_a_block_that_existed_before_the_turn_is_not_updated(self) -> None:
        await open_studio_session(get_context())
        payload = UpdateXBlockPayload(course_id=COURSE_KEY, locator=EXISTING_HTML, data="<p>Changed</p>")

        with pytest.raises(StudioToolRefused, match="can only change blocks it created in this reply"):
            await openedx_update_xblock(payload)

    async def test_a_block_the_turn_created_can_be_updated(self) -> None:
        turn = await open_studio_session(get_context())
        http = get_studio_http(http_response(200, json.dumps({"locator": NEW_HTML})), http_response(200, "{}"))
        create = XBlockPayload(course_id=COURSE_KEY, parent_locator=UNIT, category="html", display_name="Intro")
        update = UpdateXBlockPayload(course_id=COURSE_KEY, locator=NEW_HTML, data="<p>Hello</p>")

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            await openedx_create_xblock(create)
            result = await openedx_update_xblock(update)

        assert result == {"response": {}}
        assert turn is not None
        assert [(change.action, change.locator) for change in turn.changes] == [("created", NEW_HTML)]

    async def test_blocks_of_the_course_can_be_read(self) -> None:
        await open_studio_session(get_context("outline", None))
        http = get_studio_http(http_response(200, '{"id": "x"}'))

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            result = await openedx_get_block_contentstore(BlockContentArgs(course_id=COURSE_KEY, locator=EXISTING_HTML))

        assert result == {"response": {"id": "x"}}


COURSE_BLOCK = "block-v1:Acme+BIO101+2027+type@course+block@course"
NEW_SECTION = "block-v1:Acme+BIO101+2027+type@chapter+block@s1"
NEW_SUBSECTION = "block-v1:Acme+BIO101+2027+type@sequential+block@q1"
NEW_UNIT = "block-v1:Acme+BIO101+2027+type@vertical+block@v1"


class TestTheOutlinePageWritesAnywhereInTheCourse:
    async def create_block(self, parent: str, category: str, name: str, created: str) -> dict[str, Any]:
        """Create one block through the tool, with Studio answering that ``created`` now exists."""
        http = get_studio_http(http_response(200, json.dumps({"locator": created})))
        payload = XBlockPayload(course_id=COURSE_KEY, parent_locator=parent, category=category, display_name=name)
        with patch("sparkth.lib.http.ClientSession", return_value=http):
            return await openedx_create_xblock(payload)

    @pytest.mark.parametrize("block_key", [None, SUBSECTION], ids=["no-block", "author-pointed-at-a-subsection"])
    async def test_sections_subsections_units_and_components_are_created_and_listed_in_order(
        self, block_key: str | None
    ) -> None:
        turn = await open_studio_session(get_context("outline", block_key))

        await self.create_block(COURSE_BLOCK, "chapter", "Week 3", NEW_SECTION)
        await self.create_block(NEW_SECTION, "sequential", "Respiration", NEW_SUBSECTION)
        await self.create_block(NEW_SUBSECTION, "vertical", "Glycolysis", NEW_UNIT)
        await self.create_block(NEW_UNIT, "html", "Net ATP yield", NEW_HTML)

        assert turn is not None
        assert [
            (change.action, change.block_type, change.locator, change.parent_locator) for change in turn.changes
        ] == [
            ("created", "chapter", NEW_SECTION, COURSE_BLOCK),
            ("created", "sequential", NEW_SUBSECTION, NEW_SECTION),
            ("created", "vertical", NEW_UNIT, NEW_SUBSECTION),
            ("created", "html", NEW_HTML, NEW_UNIT),
        ]
        assert [change.display_name for change in turn.changes] == [
            "Week 3",
            "Respiration",
            "Glycolysis",
            "Net ATP yield",
        ]

    async def test_a_component_is_created_in_a_unit_that_already_existed(self) -> None:
        turn = await open_studio_session(get_context("outline", None))
        http = get_studio_http(http_response(200, json.dumps({"locator": NEW_HTML})), http_response(200, "{}"))
        payload = ProblemOrHtmlArgs(
            course_id=COURSE_KEY, unit_locator=OTHER_UNIT, kind=Component.HTML, display_name="Summary", data="<p>Hi</p>"
        )

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            result = await openedx_create_problem_or_html(payload)

        assert result["response"]["locator"] == NEW_HTML
        assert turn is not None
        assert [(change.locator, change.parent_locator) for change in turn.changes] == [(NEW_HTML, OTHER_UNIT)]

    @pytest.mark.parametrize("category", ["course", "about", "static_tab", "course_info"])
    @pytest.mark.parametrize(
        ("surface", "block_key", "parent"),
        [("unit", UNIT, UNIT), ("outline", None, COURSE_BLOCK), ("outline", None, OTHER_UNIT)],
        ids=["unit-page", "outline-under-the-course", "outline-under-a-unit"],
    )
    async def test_a_block_open_edx_publishes_at_once_and_is_no_part_of_the_outline_is_never_created(
        self, surface: str, block_key: str | None, parent: str, category: str
    ) -> None:
        await open_studio_session(get_context(surface, block_key))
        http = get_studio_http()
        payload = XBlockPayload(course_id=COURSE_KEY, parent_locator=parent, category=category, display_name="Live")

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            with pytest.raises(StudioToolRefused):
                await openedx_create_xblock(payload)

        assert get_requests(http) == []

    @pytest.mark.parametrize(
        ("category", "parent", "message"),
        [
            ("sequential", OTHER_UNIT, "A subsection can only be created inside a section"),
            ("chapter", OTHER_UNIT, "A section can only be created inside the course"),
            ("chapter", SUBSECTION, "A section can only be created inside the course"),
            ("sequential", COURSE_BLOCK, "A subsection can only be created inside a section"),
            ("vertical", COURSE_BLOCK, "A unit can only be created inside a subsection"),
            ("vertical", OTHER_UNIT, "A unit can only be created inside a subsection"),
            ("html", SUBSECTION, "A component can only be created inside a unit"),
            ("html", COURSE_BLOCK, "A component can only be created inside a unit"),
            ("html", EXISTING_HTML, "A component can only be created inside a unit"),
        ],
    )
    async def test_a_block_is_only_created_under_the_kind_of_parent_the_outline_gives_it(
        self, category: str, parent: str, message: str
    ) -> None:
        await open_studio_session(get_context("outline", None))
        http = get_studio_http()
        payload = XBlockPayload(course_id=COURSE_KEY, parent_locator=parent, category=category, display_name="X")

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            with pytest.raises(StudioToolRefused, match=message):
                await openedx_create_xblock(payload)

        assert get_requests(http) == []

    async def test_a_component_or_an_activity_is_not_created_outside_a_unit(self) -> None:
        await open_studio_session(get_context("outline", None))
        component = ProblemOrHtmlArgs(course_id=COURSE_KEY, unit_locator=SUBSECTION, kind=Component.HTML)
        activity = AddPluginContentArgs(course_id=COURSE_KEY, unit_locator=COURSE_BLOCK, contributor="activities")

        with pytest.raises(StudioToolRefused, match="A component can only be created inside a unit"):
            await openedx_create_problem_or_html(component)
        with pytest.raises(StudioToolRefused, match="A component can only be created inside a unit"):
            await openedx_add_plugin_content(activity)

    async def test_a_block_outside_the_course_is_still_refused(self) -> None:
        await open_studio_session(get_context("outline", None))
        payload = XBlockPayload(
            course_id=COURSE_KEY, parent_locator=OTHER_COURSE_UNIT, category="html", display_name="X"
        )

        with pytest.raises(StudioToolRefused, match="does not belong to the course that is open"):
            await openedx_create_xblock(payload)

    async def test_a_block_that_existed_before_the_turn_is_still_not_updated(self) -> None:
        await open_studio_session(get_context("outline", None))
        payload = UpdateXBlockPayload(course_id=COURSE_KEY, locator=EXISTING_HTML, data="<p>Changed</p>")

        with pytest.raises(StudioToolRefused, match="can only change blocks it created in this reply"):
            await openedx_update_xblock(payload)

    async def test_a_block_the_turn_created_can_be_renamed(self) -> None:
        turn = await open_studio_session(get_context("outline", None))
        await self.create_block(COURSE_BLOCK, "chapter", "Week 3", NEW_SECTION)
        http = get_studio_http(http_response(200, "{}"))
        payload = UpdateXBlockPayload(course_id=COURSE_KEY, locator=NEW_SECTION, metadata={"display_name": "Week 4"})

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            result = await openedx_update_xblock(payload)

        assert result == {"response": {}}
        assert turn is not None
        assert [(change.action, change.display_name) for change in turn.changes] == [("created", "Week 4")]

    async def test_publishing_is_still_refused(self) -> None:
        await open_studio_session(get_context("outline", None))

        with pytest.raises(StudioToolRefused, match="Compose never publishes"):
            await openedx_publish_content(PublishContentArgs(course_id=COURSE_KEY, locator=COURSE_BLOCK))


async def build_activity(course_id: str, option_id: str | None) -> ContentBlock:
    return ContentBlock("Quick check", "pxc", {"activity": "mcq"})


@pytest.fixture
def activity_contributor() -> Iterator[ContentContributor]:
    """A content contributor that builds an activity for Open edX, gone when its plugin is collected."""
    plugin = SparkthPlugin("stub-activities")
    contributor = ContentContributor("activities", "Builds an activity", {"openedx": build_activity})
    register_content_contributor(plugin, contributor)
    yield contributor
    del plugin
    gc.collect()


@pytest.mark.usefixtures("activity_contributor", "default_user_roles")
class TestCourseSettings:
    async def test_an_activity_is_added_to_the_open_unit_when_the_course_allows_activities(self) -> None:
        turn = await open_studio_session(get_context())
        created = "block-v1:Acme+BIO101+2027+type@pxc+block@a1"
        http = get_studio_http(http_response(200, json.dumps({"locator": created})), http_response(200, "{}"))
        payload = AddPluginContentArgs(course_id=COURSE_KEY, unit_locator=UNIT, contributor="activities")

        with patch("sparkth.lib.http.ClientSession", return_value=http):
            result = await openedx_add_plugin_content(payload)

        assert result == {"response": {"locator": created, "category": "pxc"}}
        assert turn is not None
        assert [(change.action, change.block_type, change.display_name) for change in turn.changes] == [
            ("created", "pxc", "Quick check")
        ]

    async def test_a_course_that_switched_activities_off_refuses_them(self) -> None:
        await open_studio_session(get_context(), settings={"allow_activities": False})
        payload = AddPluginContentArgs(course_id=COURSE_KEY, unit_locator=UNIT, contributor="activities")

        with pytest.raises(StudioToolRefused, match="Activities are switched off for this course"):
            await openedx_add_plugin_content(payload)

    async def test_an_activity_outside_the_open_unit_is_refused(self) -> None:
        await open_studio_session(get_context())
        payload = AddPluginContentArgs(course_id=COURSE_KEY, unit_locator=OTHER_UNIT, contributor="activities")

        with pytest.raises(StudioToolRefused, match="can only add components to the unit that is open"):
            await openedx_add_plugin_content(payload)


def test_an_access_answer_without_settings_allows_everything() -> None:
    access = CourseAccess.model_validate(get_access_body())

    assert (access.settings.enabled, access.settings.allow_activities, access.settings.allow_documents) == (
        True,
        True,
        True,
    )


def test_an_access_answer_carries_the_courses_settings() -> None:
    settings = {"enabled": True, "allow_activities": False, "allow_documents": False}

    access = CourseAccess.model_validate(get_access_body(settings=settings))

    assert (access.settings.allow_activities, access.settings.allow_documents) == (False, False)
