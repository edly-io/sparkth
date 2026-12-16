"""Tests for changing blocks that existed before a Studio turn: what may change, and what is kept to undo it."""

from typing import Any
from unittest.mock import patch

import pytest

from sparkth.plugins.compose.lib.studio import StudioTurn
from sparkth.plugins.openedx.exceptions import StudioToolRefused
from sparkth.plugins.openedx.schemas import (
    ProblemOrHtmlArgs,
    ReorderOutlineArgs,
    ReorderUnitArgs,
    UpdateXBlockPayload,
    XBlockPayload,
)
from sparkth.plugins.openedx.tests.fake_studio import FakeBlock, FakeStudio
from sparkth.plugins.openedx.tests.studio_helpers import COURSE_KEY
from sparkth.plugins.openedx.tests.test_studio_tools import (  # noqa: F401
    get_context,
    open_studio_session,
    registered_site,
)
from sparkth.plugins.openedx.tools import (
    openedx_create_problem_or_html,
    openedx_create_xblock,
    openedx_reorder_outline_children,
    openedx_reorder_unit_components,
    openedx_update_xblock,
)

COURSE_BLOCK = "block-v1:Acme+BIO101+2027+type@course+block@course"
SECTION = "block-v1:Acme+BIO101+2027+type@chapter+block@s1"
SUBSECTION = "block-v1:Acme+BIO101+2027+type@sequential+block@sub1"
UNIT = "block-v1:Acme+BIO101+2027+type@vertical+block@unit1"
OTHER_UNIT = "block-v1:Acme+BIO101+2027+type@vertical+block@unit2"
INTRO = "block-v1:Acme+BIO101+2027+type@html+block@intro"
QUIZ = "block-v1:Acme+BIO101+2027+type@problem+block@quiz"
VIDEO = "block-v1:Acme+BIO101+2027+type@video+block@clip"
ELSEWHERE = "block-v1:Acme+BIO101+2027+type@html+block@elsewhere"

EXISTING_STRUCTURE = (
    "Compose cannot change a section or a subsection that already existed: Open edX would publish the change "
    "at once. The author can change it in Studio. Nothing was changed."
)

pytestmark = pytest.mark.usefixtures("fake_redis", "registered_site")


def get_course() -> FakeStudio:
    """A course whose open unit holds an html component, a problem and a video, and a second unit."""
    return FakeStudio(
        {
            COURSE_BLOCK: FakeBlock("course", "Biology", children=[SECTION]),
            SECTION: FakeBlock("chapter", "Week 1", children=[SUBSECTION]),
            SUBSECTION: FakeBlock("sequential", "Respiration", children=[UNIT, OTHER_UNIT]),
            UNIT: FakeBlock("vertical", "Glycolysis", children=[INTRO, QUIZ, VIDEO]),
            OTHER_UNIT: FakeBlock("vertical", "Krebs cycle", children=[ELSEWHERE]),
            INTRO: FakeBlock("html", "Intro", "<p>Cells make ATP.</p>"),
            QUIZ: FakeBlock(
                "problem",
                "Quiz",
                "<problem><p>Q?</p></problem>",
                {"max_attempts": 2, "markdown": "Q?", "markdown_edited": True},
            ),
            VIDEO: FakeBlock("video", "Clip", "<video/>"),
            ELSEWHERE: FakeBlock("html", "Elsewhere", "<p>Other unit.</p>"),
        }
    )


async def update(studio: FakeStudio, locator: str, data: str | None = None, **metadata: Any) -> dict[str, Any]:
    payload = UpdateXBlockPayload(course_id=COURSE_KEY, locator=locator, data=data, metadata=metadata or None)
    with patch("sparkth.lib.http.ClientSession", return_value=studio):
        return await openedx_update_xblock(payload)


async def reorder(studio: FakeStudio, unit: str, children: list[str]) -> dict[str, Any]:
    payload = ReorderUnitArgs(course_id=COURSE_KEY, unit_locator=unit, children=children)
    with patch("sparkth.lib.http.ClientSession", return_value=studio):
        return await openedx_reorder_unit_components(payload)


async def reorder_outline(studio: FakeStudio, parent: str, children: list[str]) -> dict[str, Any]:
    payload = ReorderOutlineArgs(course_id=COURSE_KEY, parent_locator=parent, children=children)
    with patch("sparkth.lib.http.ClientSession", return_value=studio):
        return await openedx_reorder_outline_children(payload)


async def create(studio: FakeStudio, parent: str, category: str, display_name: str) -> str:
    payload = XBlockPayload(course_id=COURSE_KEY, parent_locator=parent, category=category, display_name=display_name)
    with patch("sparkth.lib.http.ClientSession", return_value=studio):
        locator: str = (await openedx_create_xblock(payload))["response"]["locator"]
    return locator


def get_entries(turn: StudioTurn | None) -> list[tuple[str, str, list[str] | None]]:
    assert turn is not None
    return [(change.action, change.locator, change.changed_fields) for change in turn.changes]


class TestEditingFromAUnitPage:
    async def test_a_component_of_the_open_unit_is_renamed_and_listed_as_updated(self) -> None:
        turn = await open_studio_session(get_context())
        studio = get_course()

        result = await update(studio, INTRO, display_name="Starting point")

        assert "response" in result
        assert studio.blocks[INTRO].display_name == "Starting point"
        assert turn is not None
        [change] = turn.changes
        assert (change.action, change.changed_fields, change.display_name) == (
            "updated",
            ["display_name"],
            "Starting point",
        )
        assert (change.parent_locator, change.block_type, change.undone) == (UNIT, "html", False)

    async def test_the_block_as_it_was_is_kept_once_however_often_it_changes(self) -> None:
        turn = await open_studio_session(get_context())
        studio = get_course()

        await update(studio, INTRO, "<p>First rewrite.</p>")
        await update(studio, INTRO, "<p>Second rewrite.</p>", display_name="Starting point")

        assert get_entries(turn) == [("updated", INTRO, ["data", "display_name"])]
        assert turn is not None
        before = turn.snapshots[INTRO]["before"]
        assert (before["data"], before["display_name"]) == ("<p>Cells make ATP.</p>", "Intro")
        assert turn.snapshots[INTRO]["parent"] == UNIT
        assert set(turn.snapshots[INTRO]["after"]) == {"data", "display_name"}

    async def test_a_change_studio_cannot_be_read_back_after_is_still_listed_and_never_undone_blindly(
        self,
    ) -> None:
        turn = await open_studio_session(get_context())
        studio = get_course()
        studio.fails_reads_after_a_change = True

        result = await update(studio, INTRO, "<p>Rewritten.</p>")

        assert "response" in result
        assert get_entries(turn) == [("updated", INTRO, ["data"])]
        assert turn is not None
        assert turn.changes[0].display_name == "Intro"
        assert turn.snapshots[INTRO]["after"] == {}

    async def test_a_component_of_another_unit_is_not_changed(self) -> None:
        await open_studio_session(get_context())
        studio = get_course()

        with pytest.raises(StudioToolRefused, match="can only change the open unit"):
            await update(studio, ELSEWHERE, display_name="Moved")

        assert studio.get_changes(ELSEWHERE) == []

    async def test_the_open_unit_is_renamed_but_its_content_is_not_changed(self) -> None:
        turn = await open_studio_session(get_context())
        studio = get_course()

        await update(studio, UNIT, display_name="Glycolysis, step by step")
        with pytest.raises(StudioToolRefused, match="cannot change data on a block of type 'vertical'"):
            await update(studio, UNIT, "<p>Not a unit's content.</p>")

        assert get_entries(turn) == [("updated", UNIT, ["display_name"])]

    async def test_a_problems_settings_are_changed_and_its_old_markdown_is_dropped(self) -> None:
        turn = await open_studio_session(get_context())
        studio = get_course()

        await update(studio, QUIZ, "<problem><p>New?</p></problem>", max_attempts=3, showanswer="finished")

        [change] = studio.get_changes(QUIZ)
        assert change["metadata"] == {
            "max_attempts": 3,
            "showanswer": "finished",
            "markdown": None,
            "markdown_edited": False,
        }
        assert get_entries(turn) == [("updated", QUIZ, ["data", "max_attempts", "showanswer"])]
        assert turn is not None
        assert turn.snapshots[QUIZ]["before"]["settings"]["markdown"] == "Q?"

    @pytest.mark.parametrize(
        "setting",
        ["start", "due", "visible_to_staff_only", "group_access", "graded", "format", "days_early_for_beta"],
    )
    @pytest.mark.parametrize("surface", ["unit", "outline"])
    async def test_release_visibility_and_grading_settings_are_never_changed(self, setting: str, surface: str) -> None:
        await open_studio_session(get_context(surface, UNIT if surface == "unit" else None))
        studio = get_course()

        with pytest.raises(StudioToolRefused, match=f"Compose never changes {setting}"):
            await update(studio, QUIZ, **{setting: "2030-01-01"})

        assert studio.get_changes(QUIZ) == []

    async def test_only_the_title_of_a_component_of_another_type_is_changed(self) -> None:
        await open_studio_session(get_context())
        studio = get_course()

        await update(studio, VIDEO, display_name="Animation")
        with pytest.raises(StudioToolRefused, match="cannot change data on a block of type 'video'"):
            await update(studio, VIDEO, "<video src='x'/>")

    async def test_a_block_the_turn_created_is_listed_once_as_created_and_kept_no_record(self) -> None:
        turn = await open_studio_session(get_context())
        studio = get_course()
        create = XBlockPayload(course_id=COURSE_KEY, parent_locator=UNIT, category="html", display_name="Draft")
        with patch("sparkth.lib.http.ClientSession", return_value=studio):
            created = (await openedx_create_xblock(create))["response"]["locator"]

        await update(studio, created, "<p>Hello</p>", display_name="Summary")

        assert get_entries(turn) == [("created", created, None)]
        assert turn is not None
        assert turn.snapshots == {}
        assert turn.changes[0].display_name == "Summary"

    @pytest.mark.parametrize(
        "asset",
        [
            "/asset-v1:Acme+BIO101+2027+type@asset+block@cell.png",
            "https://lms.acme.example/asset-v1:Acme+BIO101+2027+type@asset+block@cell.png",
            "/assets/courseware/v1/0123456789abcdef0123456789abcdef/asset-v1:Acme+BIO101+2027+type@asset+block@cell.png",
            "https://studio.acme.example/assets/courseware/v1/0123456789abcdef0123456789abcdef"
            "/asset-v1:Acme+BIO101+2027+type@asset+block@cell.png",
            "/assets/courseware/0123456789abcdef0123456789abcdef/asset-v1:Acme+BIO101+2027+type@asset+block@cell.png",
            # The form a live Studio returns: the versioned path ends the key with "block/" rather than "block@".
            "/assets/courseware/v1/0123456789abcdef0123456789abcdef/asset-v1:Acme+BIO101+2027+type@asset+block/cell.png",
        ],
        ids=["plain", "plain-with-host", "versioned", "versioned-with-host", "versioned-without-v", "versioned-path"],
    )
    async def test_asset_links_read_from_studio_are_written_back_as_static_links(self, asset: str) -> None:
        await open_studio_session(get_context())
        studio = get_course()

        await update(studio, INTRO, f'<p><img src="{asset}"/><a href="{asset}">cell</a></p>')

        assert studio.blocks[INTRO].data == '<p><img src="/static/cell.png"/><a href="/static/cell.png">cell</a></p>'

    async def test_a_new_problem_cannot_be_given_a_release_setting(self) -> None:
        await open_studio_session(get_context())
        payload = ProblemOrHtmlArgs(course_id=COURSE_KEY, unit_locator=UNIT, metadata={"due": "2030-01-01"})

        with pytest.raises(StudioToolRefused, match="Compose never changes due"):
            await openedx_create_problem_or_html(payload)

    @pytest.mark.parametrize("key", ["children", "data"])
    async def test_content_sent_as_a_setting_is_refused(self, key: str) -> None:
        await open_studio_session(get_context())
        studio = get_course()

        with pytest.raises(StudioToolRefused, match=f"{key} cannot be sent as a setting"):
            value = [QUIZ, INTRO, VIDEO] if key == "children" else "<p>x</p>"
            payload = UpdateXBlockPayload(course_id=COURSE_KEY, locator=UNIT, metadata={key: value})
            with patch("sparkth.lib.http.ClientSession", return_value=studio):
                await openedx_update_xblock(payload)

        assert studio.get_changes(UNIT) == []

    @pytest.mark.parametrize(
        "root",
        [
            '<problem due="2030-01-01">',
            '<problem graded="true">',
            '<problem visible_to_staff_only="true">',
            "<problem weight='5'>",
            '<?xml version="1.0"?>\n<problem\n  start="2030-01-01">',
            '\ufeff<!DOCTYPE problem>\n<!-- a note -->\n<?pi x?><problem due="2030-01-01">',
        ],
        ids=["due", "graded", "visible-to-staff-only", "weight", "declaration-and-newlines", "bom-doctype-comment"],
    )
    async def test_a_problems_olx_cannot_carry_settings_on_its_root(self, root: str) -> None:
        await open_studio_session(get_context())
        studio = get_course()
        olx = f"{root}<p>Q?</p></problem>"
        created = ProblemOrHtmlArgs(course_id=COURSE_KEY, unit_locator=UNIT, data=olx)

        with pytest.raises(StudioToolRefused, match="cannot set .* on its <problem> element"):
            await update(studio, QUIZ, olx)
        with patch("sparkth.lib.http.ClientSession", return_value=studio):
            with pytest.raises(StudioToolRefused, match="cannot set .* on its <problem> element"):
                await openedx_create_problem_or_html(created)

        assert studio.get_changes(QUIZ) == []
        assert not [request for request in studio.requests if request[0] == "POST"]

    @pytest.mark.parametrize(
        "olx",
        [
            "<problem due=2030>",
            "<!-- unclosed <problem due='2030'>",
            "<!DOCTYPE problem [<!ENTITY x 'y'>]><problem due='2030'>",
            "<!--a-->" * 40 + "<p>x</p><problem>",
        ],
        ids=["unquoted", "unclosed-comment", "doctype-subset", "many-comments"],
    )
    async def test_a_problem_root_that_cannot_be_read_is_refused(self, olx: str) -> None:
        await open_studio_session(get_context())
        studio = get_course()

        with pytest.raises(StudioToolRefused, match="could not be read"):
            await update(studio, QUIZ, olx)

        assert studio.get_changes(QUIZ) == []

    async def test_a_problems_olx_may_name_itself_and_its_allowed_settings(self) -> None:
        await open_studio_session(get_context())
        studio = get_course()

        result = await update(studio, QUIZ, '<problem display_name="Quiz" max_attempts="2"><p>Q?</p></problem>')

        assert "response" in result

    async def test_the_weight_of_a_problem_that_existed_is_not_changed(self) -> None:
        await open_studio_session(get_context())
        studio = get_course()

        with pytest.raises(StudioToolRefused, match="cannot change weight on a block of type 'problem' that existed"):
            await update(studio, QUIZ, weight=3)

    async def test_a_block_the_turn_created_takes_any_setting_but_release_ones(self) -> None:
        turn = await open_studio_session(get_context())
        studio = get_course()
        create = XBlockPayload(course_id=COURSE_KEY, parent_locator=UNIT, category="video", display_name="Clip")
        with patch("sparkth.lib.http.ClientSession", return_value=studio):
            created = (await openedx_create_xblock(create))["response"]["locator"]

        result = await update(studio, created, download_video=True, weight=2)
        with pytest.raises(StudioToolRefused, match="Compose never changes visible_to_staff_only"):
            await update(studio, created, visible_to_staff_only=True)

        assert "response" in result
        assert studio.blocks[created].metadata == {"download_video": True, "weight": 2}
        assert get_entries(turn) == [("created", created, None)]


class TestEditingFromTheOutline:
    async def test_a_unit_or_component_anywhere_in_the_course_is_changed(self) -> None:
        turn = await open_studio_session(get_context("outline", None))
        studio = get_course()

        await update(studio, OTHER_UNIT, display_name="Krebs cycle in brief")
        await update(studio, ELSEWHERE, "<p>Rewritten.</p>")

        assert get_entries(turn) == [
            ("updated", OTHER_UNIT, ["display_name"]),
            ("updated", ELSEWHERE, ["data"]),
        ]

    @pytest.mark.parametrize("block", [SECTION, SUBSECTION], ids=["section", "subsection"])
    async def test_a_section_or_subsection_that_existed_is_not_changed(self, block: str) -> None:
        await open_studio_session(get_context("outline", None))
        studio = get_course()

        with pytest.raises(StudioToolRefused) as refused:
            await update(studio, block, display_name="Renamed")

        assert str(refused.value) == EXISTING_STRUCTURE
        assert studio.get_changes(block) == []

    async def test_a_section_the_turn_created_is_renamed(self) -> None:
        turn = await open_studio_session(get_context("outline", None))
        studio = get_course()
        create = XBlockPayload(course_id=COURSE_KEY, parent_locator=COURSE_BLOCK, category="chapter", display_name="W")
        with patch("sparkth.lib.http.ClientSession", return_value=studio):
            created = (await openedx_create_xblock(create))["response"]["locator"]

        await update(studio, created, display_name="Week 2")

        assert get_entries(turn) == [("created", created, None)]

    async def test_the_course_block_is_never_changed(self) -> None:
        await open_studio_session(get_context("outline", None))

        with pytest.raises(StudioToolRefused, match="Compose cannot change a block of type 'course'"):
            await update(get_course(), COURSE_BLOCK, display_name="Biology 2")


class TestReorderingAUnit:
    async def test_the_components_of_the_open_unit_are_put_in_a_new_order(self) -> None:
        turn = await open_studio_session(get_context())
        studio = get_course()

        result = await reorder(studio, UNIT, [QUIZ, INTRO, VIDEO])

        assert "response" in result
        assert studio.blocks[UNIT].children == [QUIZ, INTRO, VIDEO]
        assert get_entries(turn) == [("updated", UNIT, ["children"])]
        assert turn is not None
        before = turn.snapshots[UNIT]["before"]["children"]
        assert [child["locator"] for child in before] == [INTRO, QUIZ, VIDEO]
        assert turn.snapshots[UNIT]["after"]["children"] == [QUIZ, INTRO, VIDEO]

    @pytest.mark.parametrize(
        "children",
        [[QUIZ, INTRO], [QUIZ, INTRO, VIDEO, ELSEWHERE], [QUIZ, QUIZ, VIDEO]],
        ids=["one-left-out", "one-added", "one-twice"],
    )
    async def test_an_order_that_adds_or_leaves_out_a_component_is_refused(self, children: list[str]) -> None:
        await open_studio_session(get_context())
        studio = get_course()

        result = await reorder(studio, UNIT, children)

        assert result["error"]["message"] == (
            "The new order must list each component the unit holds now exactly once, and nothing else. "
            "Nothing was changed."
        )
        assert studio.get_changes(UNIT) == []

    async def test_another_unit_is_not_reordered_from_a_unit_page(self) -> None:
        await open_studio_session(get_context())
        studio = get_course()

        with pytest.raises(StudioToolRefused, match="can only change the open unit"):
            await reorder(studio, OTHER_UNIT, [ELSEWHERE])

    async def test_only_a_unit_is_reordered(self) -> None:
        await open_studio_session(get_context("outline", None))
        studio = get_course()

        result = await reorder(studio, SUBSECTION, [OTHER_UNIT, UNIT])

        assert result["error"]["message"] == (
            "openedx_reorder_unit_components puts the components of a unit in a new order. Use "
            "openedx_reorder_outline_children for the sections of the course, the subsections of a section or "
            "the units of a subsection. Nothing was changed."
        )
        assert studio.requests == []


class TestReorderingTheOutline:
    async def test_a_new_section_is_put_at_the_start_of_the_course(self) -> None:
        turn = await open_studio_session(get_context("outline", None))
        studio = get_course()
        created = await create(studio, COURSE_BLOCK, "chapter", "Course Learning Objectives")

        result = await reorder_outline(studio, COURSE_BLOCK, [created, SECTION])

        assert result == {"response": {"locator": COURSE_BLOCK, "children": [created, SECTION]}}
        assert studio.blocks[COURSE_BLOCK].children == [created, SECTION]
        assert get_entries(turn) == [("created", created, None), ("updated", COURSE_BLOCK, ["children"])]
        assert turn is not None
        before = turn.snapshots[COURSE_BLOCK]["before"]["children"]
        assert [child["locator"] for child in before] == [SECTION, created]

    async def test_a_new_subsection_is_put_first_in_its_section(self) -> None:
        turn = await open_studio_session(get_context("outline", None))
        studio = get_course()
        created = await create(studio, SECTION, "sequential", "Course Learning Objectives")

        await reorder_outline(studio, SECTION, [created, SUBSECTION])

        assert studio.blocks[SECTION].children == [created, SUBSECTION]
        assert get_entries(turn) == [("created", created, None), ("updated", SECTION, ["children"])]

    async def test_the_units_of_a_subsection_that_existed_are_put_in_a_new_order(self) -> None:
        turn = await open_studio_session(get_context("outline", None))
        studio = get_course()

        await reorder_outline(studio, SUBSECTION, [OTHER_UNIT, UNIT])

        assert studio.blocks[SUBSECTION].children == [OTHER_UNIT, UNIT]
        assert get_entries(turn) == [("updated", SUBSECTION, ["children"])]
        assert studio.get_changes(SUBSECTION) == [{"children": [OTHER_UNIT, UNIT]}]

    @pytest.mark.parametrize(
        "children",
        [[UNIT], [OTHER_UNIT, UNIT, INTRO], [UNIT, UNIT], [OTHER_UNIT, UNIT, UNIT]],
        ids=["one-left-out", "one-moved-in", "one-twice", "one-twice-with-all"],
    )
    async def test_an_order_that_adds_drops_or_repeats_a_block_is_refused(self, children: list[str]) -> None:
        await open_studio_session(get_context("outline", None))
        studio = get_course()

        result = await reorder_outline(studio, SUBSECTION, children)

        assert result["error"]["message"] == (
            "The new order must list each unit the subsection holds now exactly once, and nothing else. "
            "Nothing was changed."
        )
        assert studio.get_changes(SUBSECTION) == []

    @pytest.mark.parametrize("parent", [UNIT, INTRO], ids=["unit", "component"])
    async def test_only_the_course_a_section_or_a_subsection_is_reordered(self, parent: str) -> None:
        await open_studio_session(get_context("outline", None))
        studio = get_course()

        result = await reorder_outline(studio, parent, [INTRO])

        assert result["error"]["message"] == (
            "openedx_reorder_outline_children puts the sections of the course, the subsections of a section or "
            "the units of a subsection in a new order. Use openedx_reorder_unit_components for the components "
            "of a unit. Nothing was changed."
        )
        assert studio.requests == []

    async def test_the_outline_is_not_reordered_from_a_unit_page(self) -> None:
        await open_studio_session(get_context())
        studio = get_course()

        with pytest.raises(StudioToolRefused, match="only the open unit's components"):
            await reorder_outline(studio, SUBSECTION, [OTHER_UNIT, UNIT])

        assert studio.get_changes(SUBSECTION) == []

    @pytest.mark.parametrize("parent", [COURSE_BLOCK, SECTION, SUBSECTION], ids=["course", "section", "subsection"])
    async def test_an_order_sent_as_a_setting_is_refused_on_the_outline(self, parent: str) -> None:
        await open_studio_session(get_context("outline", None))
        studio = get_course()
        payload = UpdateXBlockPayload(course_id=COURSE_KEY, locator=parent, metadata={"children": []})

        with patch("sparkth.lib.http.ClientSession", return_value=studio):
            with pytest.raises(StudioToolRefused, match="children cannot be sent as a setting"):
                await openedx_update_xblock(payload)

        assert studio.get_changes(parent) == []

    async def test_an_existing_section_still_keeps_its_title(self) -> None:
        await open_studio_session(get_context("outline", None))
        studio = get_course()
        await reorder_outline(studio, SECTION, [SUBSECTION])

        with pytest.raises(StudioToolRefused):
            await update(studio, SECTION, display_name="Renamed")
