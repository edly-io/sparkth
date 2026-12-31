import gc
from collections.abc import Iterator
from typing import Any, cast

import pytest
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.models.plugin import UserPluginPreference
from sparkth.lib.auth import bind_current_user_id, current_user_id
from sparkth.lib.frontend.hooks import DISPLAY_INFO, DisplayInfo
from sparkth.lib.mcp.exceptions import ToolFailure
from sparkth.lib.permissions import PLUGIN_USE
from sparkth.lib.plugins import SparkthPlugin
from sparkth.lib.rag import bind_readable_document_ids
from sparkth.lib.testing import create_plugin, grant_global_permission, make_user, restrict_plugin_use
from sparkth.lib.time_zone import bind_user_time_zone
from sparkth.plugins.storyboard.change_sets import create_change_set
from sparkth.plugins.storyboard.enums import (
    AppliedChangeStatus,
    ChangeSetKind,
    ChangeSetStatus,
    ElementKind,
    FlagKind,
    ProblemKind,
)
from sparkth.plugins.storyboard.exceptions import ChangeSetNotApplicable
from sparkth.plugins.storyboard.lib.exceptions import (
    CourseNotCreated,
    StoryboardFormatNotSupported,
    StoryboardNotReadable,
    StoryboardSourceNotConnected,
)
from sparkth.plugins.storyboard.lib.hooks import CourseWriter, StoryboardReader, register_course_writer
from sparkth.plugins.storyboard.lib.schemas import (
    AppliedChange,
    CourseChange,
    CourseIdentity,
    CourseOutline,
    FailedNode,
    StoryboardFlag,
)
from sparkth.plugins.storyboard.lib.types import CourseFile, CreatedCourse, Storyboard, StoryboardElement, TextRun
from sparkth.plugins.storyboard.models import StoryboardChangeSet, StoryboardCourse
from sparkth.plugins.storyboard.tests.helpers import (
    create_attached_document,
    create_cell,
    create_element,
    create_outline,
    create_outline_data,
    create_storyboard,
    create_stub_reader,
    get_first_component,
    get_first_unit,
    get_stub_ungradable_reason_or_none,
    register_stub_reader,
)
from sparkth.plugins.storyboard.tools import (
    STORYBOARD_TOOLS,
    get_lms_name,
    storyboard_check_outline,
    storyboard_create_course,
    storyboard_read_documents,
)

pytestmark = pytest.mark.usefixtures("default_user_roles")

TOOLS_READER_NAME = "stub-tools-docs"
TOOLS_READER_PLUGIN_NAME = "stub-tools-reader-owner"
TOOLS_READER_LABEL = "Stub Tools Docs"
EMPTY_READER_NAME = "stub-tools-empty"
TOOLS_WRITER_NAME = "stub-tools-writer"
TOOLS_WRITER_LABEL = "Stub Tools LMS"
IDENTITY = {"org": "Edly", "number": "P101", "run": "2026"}


class StubSource:
    """The storyboard the stub reader returns, and the errors it raises.

    Attributes:
        revision: The revision every read returns.
        error: An exception every read raises, or None.
        extra_elements: Elements that follow the plants storyboard's own.
        suggestions: The unaccepted suggestions every read reports.
        start_sentence: The text of the sentence that dates the first section, or None to keep the storyboard's own.
        fetched: The element id of each file fetched.
        file_error: An exception every file fetch raises, or None.
    """

    def __init__(self) -> None:
        self.fetched: list[str] = []
        self.file_error: Exception | None = None
        self.revision = "rev-1"
        self.error: Exception | None = None
        self.extra_elements: tuple[StoryboardElement, ...] = ()
        self.suggestions = 0
        self.start_sentence: str | None = None

    async def get_storyboard(self, external_id: str, document_id: int) -> Storyboard:
        """Get the plants storyboard at the current revision, or raise the set error."""
        if self.error is not None:
            raise self.error
        storyboard = create_storyboard(
            *self.extra_elements, document_id=document_id, unaccepted_suggestions=self.suggestions
        )
        elements = tuple(
            create_element(e.id, self.start_sentence)
            if self.start_sentence is not None and e.id == f"{document_id}.6"
            else e
            for e in storyboard.elements
        )
        return Storyboard(document_id, storyboard.title, self.revision, elements, storyboard.unaccepted_suggestions)

    async def get_course_file(self, element: StoryboardElement) -> CourseFile:
        """Get a small image file of the element, or raise the set error."""
        self.fetched.append(element.id)
        if self.file_error is not None:
            raise self.file_error
        return CourseFile(element.id, "leaf.png", "image/png", b"png")


class StubCourseWriter:
    """Records what the stub course writer is given.

    Attributes:
        created: The identity and title of each course it was asked to create.
        applied: The course key, changes and files of each application.
        hidden: Whether the courses it creates are hidden from learners.
        refusal: The refusal every course creation raises, or None.
        outcomes: The status and message to report for a node key, instead of applied.
    """

    def __init__(self) -> None:
        self.created: list[tuple[CourseIdentity, str]] = []
        self.applied: list[tuple[str, list[CourseChange], list[CourseFile]]] = []
        self.hidden = True
        self.refusal: CourseNotCreated | None = None
        self.outcomes: dict[str, tuple[AppliedChangeStatus, str]] = {}

    async def create_course(self, identity: CourseIdentity, title: str) -> CreatedCourse:
        """Create a course whose key is made of the identity, or raise the set refusal."""
        if self.refusal is not None:
            raise self.refusal
        self.created.append((identity, title))
        key = f"course-v1:{identity.org}+{identity.number}+{identity.run}"
        return CreatedCourse(key, f"https://studio.example/{key}", self.hidden)

    async def apply_changes(
        self, course_key: str, changes: list[CourseChange], files: list[CourseFile]
    ) -> list[AppliedChange]:
        """Report every change as applied, but those with a set outcome."""
        self.applied.append((course_key, changes, files))
        reports: list[AppliedChange] = []
        for change in changes:
            status, message = self.outcomes.get(change.node_key, (AppliedChangeStatus.APPLIED, ""))
            locator = None if status == AppliedChangeStatus.FAILED else f"block-{change.node_key}"
            reports.append(
                AppliedChange(node_key=change.node_key, status=status, locator=locator, message=message or None)
            )
        return reports


@pytest.fixture
def source() -> StubSource:
    """Create the source the stub reader reads."""
    return StubSource()


@pytest.fixture
def stub_reader(source: StubSource) -> Iterator[StoryboardReader]:
    """Register the stub reader for the test, and let its plugin go afterwards."""
    with register_stub_reader(
        TOOLS_READER_PLUGIN_NAME,
        create_stub_reader(
            TOOLS_READER_NAME,
            TOOLS_READER_LABEL,
            get_storyboard=source.get_storyboard,
            get_course_file=source.get_course_file,
        ),
    ) as reader:
        yield reader


@pytest.fixture
def course_writer() -> Iterator[StubCourseWriter]:
    """Register a course writer that records its calls, with the display name of its LMS."""
    recorder = StubCourseWriter()
    plugin = SparkthPlugin(TOOLS_WRITER_NAME)
    DISPLAY_INFO.add_item(plugin, DisplayInfo(TOOLS_WRITER_LABEL, "An LMS for the tools tests"))
    kinds = frozenset({ProblemKind.SINGLE_SELECT})
    writer = CourseWriter(
        TOOLS_WRITER_NAME, kinds, get_stub_ungradable_reason_or_none, recorder.create_course, recorder.apply_changes
    )
    register_course_writer(plugin, writer)
    yield recorder
    del plugin
    gc.collect()


async def attach_storyboard(session: AsyncSession, username: str = "author") -> int:
    """Create a user who has a storyboard attached, and act as them.

    Args:
        session: The database session.
        username: The user's name.

    Returns:
        The attached document's id, which the plants storyboard's element ids start with.
    """
    user_id = cast(int, (await make_user(session, username)).id)
    document_id = await create_attached_document(session, user_id, "doc-a", TOOLS_READER_NAME)
    bind_current_user_id(user_id)
    return document_id


def create_checked_outline(document_id: int, start: str | None = None, **changes: Any) -> CourseOutline:
    """Create the plants outline of a document for the stub writer, with a course identity.

    Args:
        document_id: The attached document the outline cites.
        start: The value of the first section's start date, or None to keep the outline's own.
        **changes: Top-level fields that replace the outline's own.

    Returns:
        The outline.
    """
    data = create_outline_data(document_id)
    data["writer"] = TOOLS_WRITER_NAME
    data["identity"] = IDENTITY
    if start is not None:
        data["sections"][0]["start"]["value"] = start
    data.update(changes)
    return create_outline(data)


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_reading_lists_every_element_of_the_attached_storyboards_in_order(
    session: AsyncSession, source: StubSource
) -> None:
    """Each element is listed with its id, kind, level and text, children indented, after the document's header."""
    document_id = await attach_storyboard(session)
    source.suggestions = 2
    runs = (
        TextRun("Hi ", bold=True),
        TextRun("there", italic=True),
        TextRun(" see "),
        TextRun("docs", link="https://d.io"),
    )
    source.extra_elements = (
        create_element(f"{document_id}.7", runs=runs),
        create_element(
            f"{document_id}.8", kind=ElementKind.TABLE, children=(create_cell(f"{document_id}.9", 0, 1, "A"),)
        ),
        create_element(f"{document_id}.11", kind=ElementKind.IMAGE, alt_text="A leaf"),
        create_element(f"{document_id}.12", kind=ElementKind.VIDEO_LINK, url="https://youtu.be/x"),
    )

    lines = (await storyboard_read_documents([document_id])).splitlines()

    assert lines[0] == f'Document {document_id} "Plants" (revision rev-1), 2 unaccepted suggestions left out'
    assert lines[1:4] == [
        f"[{document_id}.1] heading 0: Plants",
        f"[{document_id}.2] heading 1: Week 1",
        f"[{document_id}.3] heading 2: Leaves",
    ]
    assert f"[{document_id}.7] paragraph: **Hi ***there* see [docs](https://d.io)" in lines
    assert lines[lines.index(f"[{document_id}.8] table") + 1 :][:2] == [
        f"  [{document_id}.9] cell row 0 column 1",
        f"    [{document_id}.9.p] paragraph: A",
    ]
    assert f"[{document_id}.11] image: A leaf" in lines
    assert f"[{document_id}.12] video link: https://youtu.be/x" in lines


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_a_spanning_cell_is_listed_with_its_spans(session: AsyncSession, source: StubSource) -> None:
    """FC2: a cell that spans rows or columns says so, and a cell that spans neither is listed as before."""
    document_id = await attach_storyboard(session)
    prefix = f"{document_id}."
    cells = (
        create_cell(f"{prefix}9", 0, 0, "A", column_span=2),
        create_cell(f"{prefix}11", 1, 0, "B", row_span=2),
        create_cell(f"{prefix}13", 1, 1, "C"),
    )
    source.extra_elements = (create_element(f"{prefix}8", kind=ElementKind.TABLE, children=cells),)

    lines = (await storyboard_read_documents([document_id])).splitlines()

    assert f"  [{prefix}9] cell row 0 column 0, spans 1 rows and 2 columns" in lines
    assert f"  [{prefix}11] cell row 1 column 0, spans 2 rows and 1 columns" in lines
    assert f"  [{prefix}13] cell row 1 column 1" in lines


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_reading_marks_up_highlight_colour_and_underline(session: AsyncSession, source: StubSource) -> None:
    """FC6, FC1: the formatting that marks an answer is listed around the text, which is never changed."""
    document_id = await attach_storyboard(session)
    run = TextRun("Paris", bold=True, underline=True, text_color="#ff0000", highlight_color="#ffff00")
    source.extra_elements = (create_element(f"{document_id}.7", runs=(run, TextRun(" is [red]"))),)

    lines = (await storyboard_read_documents([document_id])).splitlines()

    marked = "[highlight #ffff00][colour #ff0000][underlined]**Paris**[/underlined][/colour][/highlight]"
    assert f"[{document_id}.7] paragraph: {marked} is [red]" in lines


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_reading_marks_a_highlight_with_its_colour(session: AsyncSession, source: StubSource) -> None:
    """FC6: two colours of highlight are two marks, so the listing names the colour the check compares."""
    document_id = await attach_storyboard(session)
    source.extra_elements = (
        create_element(f"{document_id}.7", runs=(TextRun("Paris", highlight_color="#ffff00"),)),
        create_element(f"{document_id}.8", runs=(TextRun("Rome", highlight_color="#00ff00"),)),
    )

    lines = (await storyboard_read_documents([document_id])).splitlines()

    assert f"[{document_id}.7] paragraph: [highlight #ffff00]Paris[/highlight]" in lines
    assert f"[{document_id}.8] paragraph: [highlight #00ff00]Rome[/highlight]" in lines


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_reading_does_not_mark_the_default_style_of_a_link(session: AsyncSession, source: StubSource) -> None:
    """FC6: Google Docs stores underline and the blue link colour on every link, so they mark no answer."""
    document_id = await attach_storyboard(session)
    docs_link = TextRun("docs", link="https://d.io", underline=True, text_color="#1155cc")
    marked_link = TextRun("map", link="https://d.io", underline=True, text_color="#1155cc", highlight_color="#ffff00")
    red_link = TextRun("red", link="https://d.io", underline=True, text_color="#ff0000")
    source.extra_elements = (create_element(f"{document_id}.7", runs=(docs_link, marked_link, red_link)),)

    lines = (await storyboard_read_documents([document_id])).splitlines()

    expected = "[docs](https://d.io)[[highlight #ffff00]map[/highlight]](https://d.io)[[colour #ff0000]red[/colour]](https://d.io)"
    assert f"[{document_id}.7] paragraph: {expected}" in lines


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_reading_marks_the_blue_of_text_that_links_nowhere(session: AsyncSession, source: StubSource) -> None:
    """FC6: the positive control of the test above: the same blue on text that links nowhere is a mark."""
    document_id = await attach_storyboard(session)
    source.extra_elements = (create_element(f"{document_id}.7", runs=(TextRun("Paris", text_color="#1155cc"),)),)

    lines = (await storyboard_read_documents([document_id])).splitlines()

    assert f"[{document_id}.7] paragraph: [colour #1155cc]Paris[/colour]" in lines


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


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_checking_for_an_lms_without_a_usable_writer_names_the_supported_lms_and_saves_nothing(
    session: AsyncSession,
) -> None:
    """An outline for an LMS no writer builds in is refused with the LMSs that can be used; no change set is saved."""
    document_id = await attach_storyboard(session)
    assert "saved" in await storyboard_check_outline(create_checked_outline(document_id))  # positive control
    saved = len((await session.exec(select(StoryboardChangeSet))).all())

    with pytest.raises(ToolFailure) as raised:
        await storyboard_check_outline(create_checked_outline(document_id, writer="stub-tools-moodle"))
    assert "can't be built in stub-tools-moodle" in str(raised.value)

    assert TOOLS_WRITER_LABEL in str(raised.value)
    assert "requested_lms and supported_lms" in str(raised.value)
    assert len((await session.exec(select(StoryboardChangeSet))).all()) == saved


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_checking_returns_every_fidelity_error_for_the_agent_to_fix(session: AsyncSession) -> None:
    """Every error the check finds is listed, one per line, and nothing is saved."""
    document_id = await attach_storyboard(session)
    data = create_outline_data(document_id)
    data["writer"] = TOOLS_WRITER_NAME
    data["identity"] = IDENTITY
    data["storyboard_revisions"] = [{"document_id": document_id, "revision": "rev-0"}]
    data["settings"] = {"title": {"element_id": f"{document_id}.99"}}

    with pytest.raises(ToolFailure) as raised:
        await storyboard_check_outline(create_outline(data))

    assert len(str(raised.value).splitlines()) >= 2
    assert f"{document_id}.99" in str(raised.value)
    assert (await session.exec(select(StoryboardChangeSet))).all() == []


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_checking_without_a_course_identity_asks_for_it_before_reading_anything(
    session: AsyncSession, source: StubSource
) -> None:
    """The ask is a normal result, not a failure, and comes before any storyboard is read or checked."""
    document_id = await attach_storyboard(session)
    source.error = RuntimeError("The storyboard was read.")
    with pytest.raises(RuntimeError):  # positive control: with an identity, the storyboard is read
        await storyboard_check_outline(create_checked_outline(document_id))

    reply = await storyboard_check_outline(create_checked_outline(document_id, identity=None))

    assert "Nothing was saved" in reply
    assert "missing_course_identity" in reply
    assert (await session.exec(select(StoryboardChangeSet))).all() == []


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_checking_without_a_course_identity_asks_for_it_even_when_the_outline_has_errors(
    session: AsyncSession,
) -> None:
    """The fidelity errors wait until the identity is given, so the author is asked at once."""
    document_id = await attach_storyboard(session)
    data = create_outline_data(document_id)
    data["writer"] = TOOLS_WRITER_NAME
    data["settings"] = {"title": {"element_id": f"{document_id}.99"}}

    reply = await storyboard_check_outline(create_outline(data))

    assert "missing_course_identity" in reply


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_checking_saves_a_create_change_set_and_returns_its_flags(
    session: AsyncSession, source: StubSource
) -> None:
    """The saved change set carries the agent's flags and the check's, the changes and the cited texts."""
    document_id = await attach_storyboard(session)
    user_id = current_user_id()
    source.suggestions = 1
    agent_flag = StoryboardFlag(kind=FlagKind.MISSING, message="No end date.")

    reply = await storyboard_check_outline(
        create_checked_outline(document_id, flags=[agent_flag.model_dump(mode="json")])
    )

    change_set = (await session.exec(select(StoryboardChangeSet))).one()
    assert reply.splitlines()[0] == f"Change set {change_set.id} saved."
    assert "Flags the author will see:" in reply
    assert "- review_later, missing: No end date." in reply
    assert change_set.user_id == user_id
    assert change_set.kind == ChangeSetKind.CREATE
    assert len(change_set.flags) == 2
    assert change_set.changes != []
    assert change_set.element_texts[f"{document_id}.5"] == "Plants make glucose."
    assert change_set.revisions == [{"document_id": document_id, "revision": "rev-1"}]


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_checking_reads_a_date_without_a_time_zone_in_the_zone_the_turn_names(
    session: AsyncSession, source: StubSource
) -> None:
    """The date gets its time, in the turn's zone, the zone is kept on the outline and the flag shows the value set."""
    document_id = await attach_storyboard(session)
    source.start_sentence = "Week 1 starts on 1 March 2026."
    bind_user_time_zone("Asia/Karachi")

    reply = await storyboard_check_outline(create_checked_outline(document_id, "2026-03-01"))

    change_set = (await session.exec(select(StoryboardChangeSet))).one()
    assert change_set.outline["author_time_zone"] == "Asia/Karachi"
    section = CourseChange.model_validate(change_set.changes[0])
    assert section.schedule is not None and section.schedule.start is not None
    assert section.schedule.start.value.isoformat() == "2026-03-01T00:00:00+05:00"
    assert (
        "- review_later, ambiguous: Date without a time or a time zone, set as 1 Mar 2026 00:00, Asia/Karachi time:"
        in reply
    )


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_checking_leaves_a_date_without_a_time_zone_unset_when_the_turn_names_no_zone(
    session: AsyncSession, source: StubSource
) -> None:
    """Without a zone the date is left out of the change and flagged as having none."""
    document_id = await attach_storyboard(session)
    source.start_sentence = "Week 1 starts on 1 March 2026."

    reply = await storyboard_check_outline(create_checked_outline(document_id, "2026-03-01"))

    change_set = (await session.exec(select(StoryboardChangeSet))).one()
    assert change_set.outline["author_time_zone"] is None
    assert CourseChange.model_validate(change_set.changes[0]).schedule is None
    assert "- review_later, ambiguous: Date without a time or a time zone: " in reply
    assert "set as" not in reply


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_checking_ignores_a_time_zone_the_agent_writes_into_the_outline(
    session: AsyncSession, source: StubSource
) -> None:
    """The zone comes from the turn, so one the agent supplies is replaced, and dropped when the turn has none."""
    document_id = await attach_storyboard(session)
    source.start_sentence = "Week 1 starts on 1 March 2026."
    outline = create_checked_outline(document_id, "2026-03-01", author_time_zone="Pacific/Auckland")
    bind_user_time_zone("Asia/Karachi")

    await storyboard_check_outline(outline)  # positive control: the turn's zone is used
    bind_user_time_zone(None)
    await storyboard_check_outline(outline)

    stored = (await session.exec(select(StoryboardChangeSet).order_by(StoryboardChangeSet.id))).all()  # type: ignore[arg-type]
    assert [change_set.outline["author_time_zone"] for change_set in stored] == ["Asia/Karachi", None]
    assert CourseChange.model_validate(stored[1].changes[0]).schedule is None


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_checking_a_clean_outline_says_there_are_no_flags(session: AsyncSession) -> None:
    """With nothing to flag, the reply says so."""
    document_id = await attach_storyboard(session)

    assert (await storyboard_check_outline(create_checked_outline(document_id))).splitlines()[-1] == "No flags."


def test_an_lms_without_display_info_is_named_after_its_writer() -> None:
    """The LMS name is the plugin's display name, or the writer's name when the plugin declared none."""
    assert get_lms_name("stub-tools-undeclared") == "stub-tools-undeclared"


async def create_checked_change_set(document_id: int, outline: CourseOutline | None = None) -> int:
    """Check an outline and get the id of the change set it saved.

    Args:
        document_id: The attached document the default outline cites.
        outline: The outline; the plants outline for the stub writer when None.

    Returns:
        The change set's id.
    """
    reply = await storyboard_check_outline(create_checked_outline(document_id) if outline is None else outline)
    return int(reply.splitlines()[0].split()[2])


def create_outline_with_image(document_id: int) -> CourseOutline:
    """Create the plants outline of a document whose text component also holds its image element (.7)."""
    data = create_outline_data(document_id)
    data["writer"] = TOOLS_WRITER_NAME
    data["identity"] = IDENTITY
    get_first_component(data)["content"].append({"element_id": f"{document_id}.7"})
    return create_outline(data)


def test_create_is_a_proposed_call_carrying_only_the_change_set_id() -> None:
    """Only the create tool needs approval, and the call carries nothing but the change set's id."""
    tool = next(tool for tool in STORYBOARD_TOOLS if tool.name == "storyboard_create_course")

    assert tool.approval_required
    assert list(tool.input_schema["properties"]) == ["change_set_id"]
    assert [tool.name for tool in STORYBOARD_TOOLS if tool.approval_required] == ["storyboard_create_course"]


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_confirm_with_a_changed_revision_is_refused_and_writes_nothing(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """A storyboard edited after the check makes the change set stale, and no course is created."""
    document_id = await attach_storyboard(session)
    change_set_id = await create_checked_change_set(document_id)
    source.revision = "rev-2"

    with pytest.raises(ToolFailure) as raised:
        await storyboard_create_course(change_set_id)
    assert "changed since the check" in str(raised.value)

    change_set = await session.get(StoryboardChangeSet, change_set_id)
    assert change_set is not None
    await session.refresh(change_set)
    assert change_set.status == ChangeSetStatus.STALE
    assert course_writer.created == []
    assert course_writer.applied == []
    assert (await session.exec(select(StoryboardCourse))).all() == []


@pytest.mark.usefixtures("stub_reader")
async def test_confirm_creates_the_course_and_saves_the_storyboard_course(
    session: AsyncSession, course_writer: StubCourseWriter
) -> None:
    """The course is created with the cited title, its changes applied, and the course and status saved."""
    document_id = await attach_storyboard(session)
    change_set_id = await create_checked_change_set(document_id)

    result = await storyboard_create_course(change_set_id)

    assert result.course_key == "course-v1:Edly+P101+2026"
    assert result.studio_url == "https://studio.example/course-v1:Edly+P101+2026"
    assert (result.sections, result.subsections, result.units, result.components) == (1, 1, 1, 1)
    assert (result.not_created, result.differs, result.not_verified) == ([], [], [])
    assert course_writer.created[0][1] == "Plants"
    assert course_writer.applied[0][0] == result.course_key
    course = (await session.exec(select(StoryboardCourse))).one()
    assert course.course_key == result.course_key
    change_set = await session.get(StoryboardChangeSet, change_set_id)
    assert change_set is not None
    await session.refresh(change_set)
    assert change_set.status == ChangeSetStatus.APPLIED


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_images_are_fetched_when_the_course_is_created_and_not_before(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """Image bytes are fetched at the confirmation, from the element read then, and handed to the writer."""
    document_id = await attach_storyboard(session)
    source.extra_elements = (
        create_element(f"{document_id}.7", kind=ElementKind.IMAGE, alt_text="A leaf", url="https://x/leaf"),
    )
    change_set_id = await create_checked_change_set(document_id, create_outline_with_image(document_id))
    assert source.fetched == []

    await storyboard_create_course(change_set_id)

    assert source.fetched == [f"{document_id}.7"]
    assert [file.element_id for file in course_writer.applied[0][2]] == [f"{document_id}.7"]


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_an_image_that_cannot_be_fetched_is_left_out_and_the_writer_still_runs(
    session: AsyncSession, source: StubSource, course_writer: StubCourseWriter
) -> None:
    """A reader refusal for one file is logged, the file is left out, and the course is still built."""
    document_id = await attach_storyboard(session)
    source.extra_elements = (
        create_element(f"{document_id}.7", kind=ElementKind.IMAGE, alt_text="A leaf", url="https://x/leaf"),
    )
    change_set_id = await create_checked_change_set(document_id, create_outline_with_image(document_id))
    source.file_error = StoryboardNotReadable(f"{document_id}.7")

    result = await storyboard_create_course(change_set_id)

    assert source.fetched == [f"{document_id}.7"]
    assert course_writer.applied[0][2] == []
    assert result.course_key is not None


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_an_image_used_by_two_components_is_fetched_once(session: AsyncSession, source: StubSource) -> None:
    """One image cited by two components is fetched once and handed to the writer once."""
    document_id = await attach_storyboard(session)
    image_id = f"{document_id}.7"
    note_id = f"{document_id}.8"
    source.extra_elements = (
        create_element(image_id, kind=ElementKind.IMAGE, alt_text="A leaf", url="https://x/l"),
        create_element(note_id, "Show the leaf again in the second component."),
    )
    data = create_outline_data(document_id)
    data["writer"] = TOOLS_WRITER_NAME
    data["identity"] = IDENTITY
    data["instructions"] = [{"element_id": note_id, "instructs": "Reuse the leaf image."}]
    components = get_first_unit(data)["components"]
    components[0]["content"].append({"element_id": image_id})
    components.append(
        {"key": "text-2", "type": "text", "content": [{"element_id": image_id}], "instruction_id": note_id}
    )
    change_set_id = await create_checked_change_set(document_id, create_outline(data))

    await storyboard_create_course(change_set_id)

    assert source.fetched == [image_id]


@pytest.mark.usefixtures("stub_reader")
async def test_a_refused_course_run_is_reported_and_the_change_set_stays_proposed(
    session: AsyncSession, course_writer: StubCourseWriter
) -> None:
    """The LMS refusing the run is told to the agent, nothing is applied, and the change set can be confirmed again."""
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
    assert (await storyboard_create_course(change_set_id)).course_key is not None  # positive control


@pytest.mark.usefixtures("stub_reader")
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
async def test_a_partly_created_course_is_reported_as_partly_applied(
    session: AsyncSession, course_writer: StubCourseWriter
) -> None:
    """A failed block is named with its reason, an unverified or changed one by name, and the status is partial."""
    document_id = await attach_storyboard(session)
    change_set_id = await create_checked_change_set(document_id)
    course_writer.outcomes = {
        "text-1": (AppliedChangeStatus.FAILED, "The problem text-1 was not built: no answer."),
        "unit-1": (AppliedChangeStatus.NOT_VERIFIED, ""),
        "section-1": (AppliedChangeStatus.DIFFERS, ""),
    }

    result = await storyboard_create_course(change_set_id)

    assert result.not_created == [FailedNode(key="text-1", reason="The problem text-1 was not built: no answer.")]
    assert result.not_verified == ["unit-1"]
    assert result.differs == ["section-1"]
    assert (result.sections, result.units, result.components) == (1, 1, 0)
    change_set = await session.get(StoryboardChangeSet, change_set_id)
    assert change_set is not None
    await session.refresh(change_set)
    assert change_set.status == ChangeSetStatus.PARTLY_APPLIED


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_a_change_set_cannot_create_a_second_course(session: AsyncSession) -> None:
    """A second confirmation is refused with a clear message, and creates no second course."""
    document_id = await attach_storyboard(session)
    change_set_id = await create_checked_change_set(document_id)
    await storyboard_create_course(change_set_id)

    with pytest.raises(ToolFailure) as raised:
        await storyboard_create_course(change_set_id)
    assert "already applied" in str(raised.value)

    assert len((await session.exec(select(StoryboardCourse))).all()) == 1


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_a_change_set_applied_by_another_call_meanwhile_is_reported(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When the change set stops being applicable while the course is built, the author is told it was not recorded."""
    document_id = await attach_storyboard(session)
    change_set_id = await create_checked_change_set(document_id)

    async def refuse_to_record(*_args: object) -> None:
        raise ChangeSetNotApplicable(change_set_id)

    monkeypatch.setattr("sparkth.plugins.storyboard.tools.create_storyboard_course", refuse_to_record)

    with pytest.raises(ToolFailure) as raised:
        await storyboard_create_course(change_set_id)
    assert "was not recorded" in str(raised.value)


@pytest.mark.usefixtures("stub_reader")
async def test_a_writer_the_author_switched_off_after_the_check_creates_nothing(
    session: AsyncSession, course_writer: StubCourseWriter
) -> None:
    """The writer is looked up again at the confirmation; a switched-off one is refused and nothing is created."""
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
async def test_a_change_set_without_a_course_identity_creates_nothing(
    session: AsyncSession, course_writer: StubCourseWriter
) -> None:
    """A change set saved without an identity is refused before the LMS is called."""
    document_id = await attach_storyboard(session)
    user_id = current_user_id()
    outline = create_checked_outline(document_id, identity=None)
    change_set = await create_change_set(ChangeSetKind.CREATE, outline, [], [], {}, user_id, session)

    with pytest.raises(ToolFailure) as raised:
        await storyboard_create_course(cast(int, change_set.id))
    assert "no course identity" in str(raised.value)

    assert course_writer.created == []


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_another_users_change_set_cannot_be_applied(session: AsyncSession) -> None:
    """A change set of another author reads as missing, and is applied for its owner."""
    document_id = await attach_storyboard(session)
    owner_id = current_user_id()
    change_set_id = await create_checked_change_set(document_id)
    other_id = cast(int, (await make_user(session, "other")).id)
    bind_current_user_id(other_id)

    with pytest.raises(ToolFailure) as raised:
        await storyboard_create_course(change_set_id)
    assert f"Change set {change_set_id} does not exist" in str(raised.value)

    bind_current_user_id(owner_id)  # positive control: the owner applies it
    assert (await storyboard_create_course(change_set_id)).course_key is not None


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_a_second_user_cannot_read_check_or_create_from_another_users_storyboards(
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
        await storyboard_check_outline(create_checked_outline(document_id))
    assert "not an attached storyboard" in str(raised.value)
    with pytest.raises(ToolFailure) as raised:
        await storyboard_create_course(change_set_id)
    assert "does not exist" in str(raised.value)

    assert course_writer.created == []
    bind_current_user_id(owner_id)
    assert (await storyboard_create_course(change_set_id)).course_key is not None


@pytest.mark.usefixtures("stub_reader")
async def test_a_change_set_that_updates_a_course_is_refused_before_the_lms_is_called(
    session: AsyncSession, course_writer: StubCourseWriter
) -> None:
    """Only a change set that creates a course is built here; an update one is refused and nothing is created."""
    document_id = await attach_storyboard(session)
    user_id = current_user_id()
    updating = await create_change_set(
        ChangeSetKind.UPDATE, create_checked_outline(document_id), [], [], {}, user_id, session
    )

    with pytest.raises(ToolFailure) as raised:
        await storyboard_create_course(cast(int, updating.id))
    assert "does not create a course" in str(raised.value)

    assert course_writer.created == []


@pytest.mark.usefixtures("stub_reader", "course_writer")
async def test_an_attached_storyboard_the_outline_leaves_out_is_refused(session: AsyncSession) -> None:
    """An outline that names only some of the attached storyboards is refused; naming all of them saves it."""
    first = await attach_storyboard(session)
    with register_stub_reader("stub-tools-empty-owner", create_stub_reader(EMPTY_READER_NAME)):
        second = await create_attached_document(session, current_user_id(), "doc-b", EMPTY_READER_NAME)
        bind_readable_document_ids([first, second])
        data = create_outline_data(first)
        data["writer"] = TOOLS_WRITER_NAME
        data["identity"] = IDENTITY
        complete = create_outline_data(first)
        complete["writer"] = TOOLS_WRITER_NAME
        complete["identity"] = IDENTITY
        complete["storyboard_revisions"].append({"document_id": second, "revision": "1"})

        with pytest.raises(ToolFailure) as raised:
            await storyboard_check_outline(create_outline(data))
        saved = await storyboard_check_outline(create_outline(complete))  # positive control

    expected = f"Document {second} is attached as a storyboard but the outline does not use it"
    assert expected in str(raised.value)
    assert "saved" in saved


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
