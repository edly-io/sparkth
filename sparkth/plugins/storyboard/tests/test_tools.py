from typing import cast

import pytest
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.models.plugin import UserPluginPreference
from sparkth.lib.auth import bind_current_user_id, current_user_id
from sparkth.lib.mcp.exceptions import ToolFailure
from sparkth.lib.permissions import PLUGIN_USE
from sparkth.lib.rag import bind_readable_document_ids
from sparkth.lib.testing import create_plugin, grant_global_permission, make_user, restrict_plugin_use
from sparkth.lib.time_zone import bind_user_time_zone
from sparkth.plugins.storyboard.enums import ChangeSetKind, ChangeSetStatus, ElementKind
from sparkth.plugins.storyboard.lib.exceptions import (
    CourseNotCreated,
    StoryboardFormatNotSupported,
    StoryboardNotReadable,
    StoryboardSourceNotConnected,
)
from sparkth.plugins.storyboard.lib.types import StoryboardElement, TextRun
from sparkth.plugins.storyboard.listing import get_element_listing_lines
from sparkth.plugins.storyboard.models import StoryboardChangeSet, StoryboardCourse
from sparkth.plugins.storyboard.schemas import CoursePlan, CourseSettingsOutline, ModuleOutline
from sparkth.plugins.storyboard.tests.helpers import (
    EMPTY_READER_NAME,
    IDENTITY,
    TOOLS_READER_LABEL,
    TOOLS_READER_NAME,
    TOOLS_WRITER_LABEL,
    TOOLS_WRITER_NAME,
    StubCourseWriter,
    StubSource,
    attach_storyboard,
    create_attached_document,
    create_cell,
    create_chunked_elements,
    create_element,
    create_module_data,
    create_plan,
    create_plan_data,
    create_settings_outline_data,
    create_stored_change_set,
    create_storyboard,
    create_stub_reader,
    register_stub_reader,
)
from sparkth.plugins.storyboard.tools import (
    STORYBOARD_TOOLS,
    get_lms_name,
    storyboard_create_course,
    storyboard_plan_course,
    storyboard_read_documents,
    storyboard_write_course_settings,
    storyboard_write_module,
)

pytestmark = pytest.mark.usefixtures("default_user_roles")


def create_checked_plan(document_id: int, **changes: object) -> CoursePlan:
    """Create the plants plan of a document for the stub writer, with a course identity.

    Args:
        document_id: The attached document the plan cites; its module starts at the section title.
        **changes: Fields that replace the plan's own.

    Returns:
        The plan.
    """
    data = create_plan_data(document_id)
    data["writer"] = TOOLS_WRITER_NAME
    data["identity"] = IDENTITY
    data.update(changes)
    return create_plan(data)


async def create_checked_change_set(document_id: int, **changes: object) -> int:
    """Plan the plants course of a document and get the id of the change set it saved.

    Args:
        document_id: The attached document the plan cites.
        **changes: Fields that replace the plan's own.

    Returns:
        The change set's id.
    """
    reply = await storyboard_plan_course(create_checked_plan(document_id, **changes))
    return int(reply.split()[2])


def get_listing_lines(document_id: int, *extra_elements: StoryboardElement) -> list[str]:
    """Get the lines that list the plants storyboard's elements, with the extra ones after its own.

    Args:
        document_id: The id of the storyboard's document.
        *extra_elements: The elements to put after the storyboard's own.

    Returns:
        The lines of the listing.
    """
    return get_element_listing_lines(create_storyboard(*extra_elements, document_id=document_id).elements)


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_reading_lists_the_course_map_and_not_every_paragraph(session: AsyncSession, source: StubSource) -> None:
    """The headings and the tables are listed, each with its id, and a paragraph is not, so the reading stays short."""
    document_id = await attach_storyboard(session)
    source.suggestions = 2
    source.extra_elements = (
        create_element(f"{document_id}.7", "A paragraph of the lesson."),
        create_element(
            f"{document_id}.8", kind=ElementKind.TABLE, children=(create_cell(f"{document_id}.9", 0, 1, "A"),)
        ),
    )

    lines = (await storyboard_read_documents([document_id])).splitlines()

    assert lines[0] == f'Document {document_id} "Plants" (revision rev-1), 2 unaccepted suggestions left out'
    assert lines[1:5] == [
        f"[{document_id}.1] heading 0: Plants",
        f"[{document_id}.2] heading 1: Week 1",
        f"[{document_id}.3] heading 2: Leaves",
        f"[{document_id}.4] heading 3: Light",
    ]
    assert f"[{document_id}.8] table: A" in lines  # positive control: a table is on the map
    assert not any("paragraph" in line for line in lines)
    assert not any(f"[{document_id}.5]" in line for line in lines)


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_reading_names_the_course_being_built_from_the_same_storyboards(
    session: AsyncSession, course_writer: StubCourseWriter
) -> None:
    """A run that stopped reads the change set to go on with, after the writers, and only for the same storyboards."""
    first = await attach_storyboard(session)
    change_set_id = await create_checked_change_set(first)
    note = f"A course is being built from these storyboards: change set {change_set_id}. "
    assert note not in await storyboard_read_documents([first])  # positive control: a plan is not a course being built
    await storyboard_create_course(change_set_id)

    with register_stub_reader("stub-tools-empty-owner", create_stub_reader(EMPTY_READER_NAME)):
        second = await create_attached_document(session, current_user_id(), "doc-b", EMPTY_READER_NAME)
        bind_readable_document_ids([first, second])
        reading = (await storyboard_read_documents([first])).splitlines()
        other = await storyboard_read_documents([second])

    assert reading[-1] == note + "Call storyboard_read_module with it to go on."
    assert reading[-2].startswith("Course writer: ")
    assert "A course is being built" not in other
    assert len(course_writer.created) == 1


@pytest.mark.usefixtures("stub_reader")
async def test_reading_names_the_writers_and_their_problem_kinds(
    session: AsyncSession, course_writer: StubCourseWriter
) -> None:
    """Every usable writer is listed with the LMS it builds in and the problem kinds it can build."""
    document_id = await attach_storyboard(session)

    listing = await storyboard_read_documents([document_id])

    line = f"Course writer: {TOOLS_WRITER_NAME} builds in {TOOLS_WRITER_LABEL} (problem kinds: single_select)"
    assert line in listing.splitlines()


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_reading_leaves_out_a_writer_the_author_switched_off(session: AsyncSession) -> None:
    """A writer whose plugin the author switched off is not listed, and is listed while it is on."""
    document_id = await attach_storyboard(session)
    user_id = current_user_id()
    plugin_row = await create_plugin(session, TOOLS_WRITER_NAME)
    assert TOOLS_WRITER_NAME in await storyboard_read_documents([document_id])  # positive control

    session.add(UserPluginPreference(user_id=user_id, plugin_id=cast(int, plugin_row.id), enabled=False))
    await session.commit()

    assert TOOLS_WRITER_NAME not in await storyboard_read_documents([document_id])


@pytest.mark.usefixtures("stub_reader")
async def test_reading_refuses_a_document_that_is_not_an_attached_storyboard(session: AsyncSession) -> None:
    """A document outside the chat's readable set is refused by id, and read once it is in the set."""
    document_id = await attach_storyboard(session)
    user_id = current_user_id()
    other = await create_attached_document(session, user_id, "doc-b", TOOLS_READER_NAME)
    bind_readable_document_ids([document_id])

    assert f"Document {document_id}" in await storyboard_read_documents([document_id])  # positive control
    with pytest.raises(ToolFailure) as raised:
        await storyboard_read_documents([other])
    assert f"Document {other}" in str(raised.value)


async def test_reading_with_no_attached_storyboard_asks_for_them_to_be_attached() -> None:
    """An empty list is refused with the instruction to end with a reply that asks for the attachment."""
    with pytest.raises(ToolFailure) as raised:
        await storyboard_read_documents([])
    assert "needs_attached_storyboards" in str(raised.value)

    assert "Create from storyboard" in str(raised.value)


@pytest.mark.usefixtures("stub_reader")
@pytest.mark.parametrize(
    ("error", "phrase"),
    [
        (StoryboardSourceNotConnected(TOOLS_READER_NAME), f"has not connected {TOOLS_READER_LABEL}"),
        (StoryboardNotReadable("doc-a"), "cannot be opened"),
        (StoryboardFormatNotSupported("doc-a"), "not in a format"),
    ],
)
async def test_reading_says_which_document_cannot_be_read_and_what_to_do(
    session: AsyncSession, source: StubSource, error: Exception, phrase: str
) -> None:
    """Each refusal of a reader names the document and has its own message."""
    document_id = await attach_storyboard(session)
    assert f"Document {document_id}" in await storyboard_read_documents([document_id])  # positive control
    source.error = error

    with pytest.raises(ToolFailure) as raised:
        await storyboard_read_documents([document_id])
    assert f"Document {document_id}" in str(raised.value)

    assert phrase in str(raised.value)


def test_the_listing_of_an_element_holds_its_id_kind_level_and_text_with_children_indented() -> None:
    """Each element is listed with its id, kind, level and text, and what it holds is indented below it."""
    runs = (
        TextRun("Hi ", bold=True),
        TextRun("there", italic=True),
        TextRun(" see "),
        TextRun("docs", link="https://d.io"),
    )
    table = create_element("12.8", kind=ElementKind.TABLE, children=(create_cell("12.9", 0, 1, "A"),))

    lines = get_listing_lines(
        12,
        create_element("12.7", runs=runs),
        table,
        create_element("12.11", kind=ElementKind.IMAGE, alt_text="A leaf"),
        create_element("12.12", kind=ElementKind.VIDEO_LINK, url="https://youtu.be/x"),
    )

    assert lines[:3] == ["[12.1] heading 0: Plants", "[12.2] heading 1: Week 1", "[12.3] heading 2: Leaves"]
    assert "[12.7] paragraph: **Hi ***there* see [docs](https://d.io)" in lines
    assert lines[lines.index("[12.8] table") + 1 :][:2] == ["  [12.9] cell row 0 column 1", "    [12.9.p] paragraph: A"]
    assert "[12.11] image: A leaf" in lines
    assert "[12.12] video link: https://youtu.be/x" in lines


def test_a_spanning_cell_is_listed_with_its_spans() -> None:
    """FC2: a cell that spans rows or columns says so, and a cell that spans neither is listed as before."""
    cells = (
        create_cell("12.9", 0, 0, "A", column_span=2),
        create_cell("12.11", 1, 0, "B", row_span=2),
        create_cell("12.13", 1, 1, "C"),
    )

    lines = get_listing_lines(12, create_element("12.8", kind=ElementKind.TABLE, children=cells))

    assert "  [12.9] cell row 0 column 0, spans 1 rows and 2 columns" in lines
    assert "  [12.11] cell row 1 column 0, spans 2 rows and 1 columns" in lines
    assert "  [12.13] cell row 1 column 1" in lines


def test_the_listing_marks_up_highlight_colour_and_underline() -> None:
    """FC6, FC1: the formatting that marks an answer is listed around the text, which is never changed."""
    run = TextRun("Paris", bold=True, underline=True, text_color="#ff0000", highlight_color="#ffff00")

    lines = get_listing_lines(12, create_element("12.7", runs=(run, TextRun(" is [red]"))))

    marked = "[highlight #ffff00][colour #ff0000][underlined]**Paris**[/underlined][/colour][/highlight]"
    assert f"[12.7] paragraph: {marked} is [red]" in lines


def test_the_listing_marks_a_highlight_with_its_colour() -> None:
    """FC6: two colours of highlight are two marks, so the listing names the colour the check compares."""
    lines = get_listing_lines(
        12,
        create_element("12.7", runs=(TextRun("Paris", highlight_color="#ffff00"),)),
        create_element("12.8", runs=(TextRun("Rome", highlight_color="#00ff00"),)),
    )

    assert "[12.7] paragraph: [highlight #ffff00]Paris[/highlight]" in lines
    assert "[12.8] paragraph: [highlight #00ff00]Rome[/highlight]" in lines


def test_the_listing_does_not_mark_the_default_style_of_a_link() -> None:
    """FC6: Google Docs stores underline and the blue link colour on every link, so they mark no answer."""
    docs_link = TextRun("docs", link="https://d.io", underline=True, text_color="#1155cc")
    marked_link = TextRun("map", link="https://d.io", underline=True, text_color="#1155cc", highlight_color="#ffff00")
    red_link = TextRun("red", link="https://d.io", underline=True, text_color="#ff0000")

    lines = get_listing_lines(12, create_element("12.7", runs=(docs_link, marked_link, red_link)))

    expected = "[docs](https://d.io)[[highlight #ffff00]map[/highlight]](https://d.io)[[colour #ff0000]red[/colour]](https://d.io)"
    assert f"[12.7] paragraph: {expected}" in lines


def test_the_listing_marks_the_blue_of_text_that_links_nowhere() -> None:
    """FC6: the positive control of the test above: the same blue on text that links nowhere is a mark."""
    lines = get_listing_lines(12, create_element("12.7", runs=(TextRun("Paris", text_color="#1155cc"),)))

    assert "[12.7] paragraph: [colour #1155cc]Paris[/colour]" in lines


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_planning_for_an_lms_without_a_usable_writer_names_the_supported_lms_and_saves_nothing(
    session: AsyncSession,
) -> None:
    """A plan for an LMS no writer builds in is refused with the LMSs that can be used; no change set is saved."""
    document_id = await attach_storyboard(session)
    assert "saved" in await storyboard_plan_course(create_checked_plan(document_id))  # positive control
    saved = len((await session.exec(select(StoryboardChangeSet))).all())

    with pytest.raises(ToolFailure) as raised:
        await storyboard_plan_course(create_checked_plan(document_id, writer="stub-tools-moodle"))
    assert "can't be built in stub-tools-moodle" in str(raised.value)

    assert TOOLS_WRITER_LABEL in str(raised.value)
    assert "requested_lms and supported_lms" in str(raised.value)
    assert len((await session.exec(select(StoryboardChangeSet))).all()) == saved


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_planning_keeps_the_time_zone_the_turn_names(session: AsyncSession) -> None:
    """The zone comes from the turn, so the saved outline holds it, and holds none when the turn names none."""
    document_id = await attach_storyboard(session)
    bind_user_time_zone("Asia/Karachi")

    await storyboard_plan_course(create_checked_plan(document_id))  # positive control: the turn's zone is kept
    bind_user_time_zone(None)
    await storyboard_plan_course(create_checked_plan(document_id))

    stored = (await session.exec(select(StoryboardChangeSet).order_by(StoryboardChangeSet.id))).all()  # type: ignore[arg-type]
    assert [change_set.outline["author_time_zone"] for change_set in stored] == ["Asia/Karachi", None]


def test_an_lms_without_display_info_is_named_after_its_writer() -> None:
    """The LMS name is the plugin's display name, or the writer's name when the plugin declared none."""
    assert get_lms_name("stub-tools-undeclared") == "stub-tools-undeclared"


def test_create_is_a_proposed_call_carrying_only_the_change_set_id() -> None:
    """Only the create tool needs approval, and the call carries nothing but the change set's id."""
    tool = next(tool for tool in STORYBOARD_TOOLS if tool.name == "storyboard_create_course")

    assert tool.approval_required
    assert list(tool.input_schema["properties"]) == ["change_set_id"]
    assert [tool.name for tool in STORYBOARD_TOOLS if tool.approval_required] == ["storyboard_create_course"]


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_a_refused_course_run_is_reported_and_the_change_set_stays_proposed(
    session: AsyncSession, course_writer: StubCourseWriter
) -> None:
    """The LMS refusing the run is told to the agent, nothing is written, and the plan can be created again."""
    document_id = await attach_storyboard(session)
    change_set_id = await create_checked_change_set(document_id)
    course_writer.refusal = CourseNotCreated("The run already exists.")

    with pytest.raises(ToolFailure) as raised:
        await storyboard_create_course(change_set_id)
    assert "The run already exists. No course was created: ask the author for another" in str(raised.value)

    assert course_writer.applied == []
    change_set = await session.get(StoryboardChangeSet, change_set_id)
    assert change_set is not None
    await session.refresh(change_set)
    assert change_set.status == ChangeSetStatus.PROPOSED
    course_writer.refusal = None
    assert "was created" in await storyboard_create_course(change_set_id)  # positive control


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_a_course_visible_to_learners_is_never_written_to(
    session: AsyncSession, course_writer: StubCourseWriter
) -> None:
    """A writer that reports the course as visible is stopped before any change is applied or recorded."""
    document_id = await attach_storyboard(session)
    change_set_id = await create_checked_change_set(document_id)
    course_writer.hidden = False

    with pytest.raises(ToolFailure) as raised:
        await storyboard_create_course(change_set_id)
    assert "visible to learners" in str(raised.value)

    assert "course-v1:Edly+P101+2026" in str(raised.value)
    assert course_writer.applied == []
    assert (await session.exec(select(StoryboardCourse))).all() == []


@pytest.mark.usefixtures("stub_reader")
async def test_a_writer_the_author_switched_off_after_the_plan_creates_nothing(
    session: AsyncSession, course_writer: StubCourseWriter
) -> None:
    """The writer is looked up again at the approval; a switched-off one is refused and nothing is created."""
    document_id = await attach_storyboard(session)
    user_id = current_user_id()
    plugin_row = await create_plugin(session, TOOLS_WRITER_NAME)
    change_set_id = await create_checked_change_set(document_id)
    session.add(UserPluginPreference(user_id=user_id, plugin_id=cast(int, plugin_row.id), enabled=False))
    await session.commit()

    with pytest.raises(ToolFailure) as raised:
        await storyboard_create_course(change_set_id)
    assert "requested_lms and supported_lms" in str(raised.value)

    assert course_writer.created == []


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_another_users_change_set_cannot_be_created(session: AsyncSession) -> None:
    """A change set of another author reads as missing, and is created for its owner."""
    document_id = await attach_storyboard(session)
    owner_id = current_user_id()
    change_set_id = await create_checked_change_set(document_id)
    other_id = cast(int, (await make_user(session, "other")).id)
    bind_current_user_id(other_id)

    with pytest.raises(ToolFailure) as raised:
        await storyboard_create_course(change_set_id)
    assert f"Change set {change_set_id} does not exist" in str(raised.value)

    bind_current_user_id(owner_id)  # positive control: the owner creates it
    assert "was created" in await storyboard_create_course(change_set_id)


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_a_second_user_cannot_read_plan_or_create_from_another_users_storyboards(
    session: AsyncSession, course_writer: StubCourseWriter
) -> None:
    """Another author's storyboards and change sets are refused to a second user, and work for their owner."""
    document_id = await attach_storyboard(session)
    owner_id = current_user_id()
    bind_readable_document_ids([document_id])
    assert f"Document {document_id}" in await storyboard_read_documents(
        [document_id]
    )  # positive controls: the owner can
    change_set_id = await create_checked_change_set(document_id)
    other_id = cast(int, (await make_user(session, "other")).id)
    assert other_id != owner_id
    await grant_global_permission(session, other_id, PLUGIN_USE.name)
    bind_current_user_id(other_id)

    with pytest.raises(ToolFailure) as raised:
        await storyboard_read_documents([document_id])
    assert "not an attached storyboard" in str(raised.value)
    with pytest.raises(ToolFailure) as raised:
        await storyboard_plan_course(create_checked_plan(document_id))
    assert "not an attached storyboard" in str(raised.value)
    with pytest.raises(ToolFailure) as raised:
        await storyboard_create_course(change_set_id)
    assert "does not exist" in str(raised.value)

    assert course_writer.created == []
    bind_current_user_id(owner_id)
    assert "was created" in await storyboard_create_course(change_set_id)


@pytest.mark.usefixtures("stub_reader")
async def test_a_change_set_that_updates_a_course_is_refused_before_the_lms_is_called(
    session: AsyncSession, course_writer: StubCourseWriter
) -> None:
    """Only a change set that creates a course is built here; an update one is refused and nothing is created."""
    await attach_storyboard(session)
    updating = await create_stored_change_set(session, current_user_id(), ChangeSetKind.UPDATE)

    with pytest.raises(ToolFailure) as raised:
        await storyboard_create_course(cast(int, updating.id))
    assert "does not create a course" in str(raised.value)

    assert course_writer.created == []


@pytest.mark.usefixtures("stub_reader")
async def test_images_are_fetched_when_the_module_is_written_and_not_before(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """Image bytes are fetched when the module that holds the image is written, and handed to the writer."""
    document_id = await attach_storyboard(session)
    prefix = f"{document_id}."
    elements = list(create_chunked_elements(document_id))
    elements[5] = create_element(f"{prefix}6", kind=ElementKind.IMAGE, alt_text="A leaf", url="https://x/leaf")
    source.elements = tuple(elements)
    change_set_id = await create_checked_change_set(
        document_id, modules=[f"{prefix}3", f"{prefix}10"], shared_parts=[f"{prefix}17"]
    )
    await storyboard_create_course(change_set_id)
    settings = CourseSettingsOutline.model_validate(create_settings_outline_data(document_id))
    await storyboard_write_course_settings(change_set_id, settings)
    assert source.fetched == []

    await storyboard_write_module(change_set_id, 1, 2, ModuleOutline.model_validate(create_module_data(document_id)))

    assert source.fetched == [f"{prefix}6"]
    assert [file.element_id for file in course_writer.applied[-1][2]] == [f"{prefix}6"]


def test_the_read_tool_is_told_to_take_every_listed_storyboard_in_order() -> None:
    """The tool's description tells the agent to pass every listed storyboard, in the order listed."""
    tool = next(tool for tool in STORYBOARD_TOOLS if tool.name == "storyboard_read_documents")

    assert "every document the conversation lists as a storyboard, in the order listed" in tool.description


@pytest.mark.usefixtures("stub_reader")
async def test_a_reader_the_author_cannot_use_is_named_by_its_label(session: AsyncSession) -> None:
    """The refusal names the reader by the label the author knows, not by its internal name."""
    document_id = await attach_storyboard(session)
    assert f"Document {document_id}" in await storyboard_read_documents([document_id])  # positive control
    await restrict_plugin_use(session, "stub-tools-other-plugin")

    with pytest.raises(ToolFailure) as raised:
        await storyboard_read_documents([document_id])

    assert f"{TOOLS_READER_LABEL} is not available to the author" in str(raised.value)
    assert TOOLS_READER_NAME not in str(raised.value)
