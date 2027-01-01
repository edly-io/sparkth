"""The Open edX course writer, against a recorded fake Studio."""

import json
import logging
import urllib.parse
from collections.abc import Callable, Generator
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from sparkth.lib.enums import Method
from sparkth.lib.exceptions import LMSRequestError
from sparkth.lib.plugins import PluginNotConfiguredError
from sparkth.plugins.openedx.client import OpenEdxClient
from sparkth.plugins.openedx.constants import OPENEDX_PLUGIN_NAME
from sparkth.plugins.openedx.course_writer import (
    OPENEDX_COURSE_WRITER,
    OPENEDX_PROBLEM_KINDS,
    apply_openedx_changes,
    create_openedx_course,
)
from sparkth.plugins.openedx.plugin import OpenEdxPlugin
from sparkth.plugins.openedx.studio.blocks import BlockDraft, get_fingerprint
from sparkth.plugins.openedx.studio.open_response import get_open_response_metadata
from sparkth.plugins.openedx.studio.problems import get_drag_and_drop_fields, get_problem_metadata
from sparkth.plugins.openedx.tests.conftest import OPENEDX_CONFIG, STUDIO_URL
from sparkth.plugins.openedx.tests.helpers import create_date, create_open_response_problem, create_problem
from sparkth.plugins.storyboard.lib import (
    AppliedChangeStatus,
    AssessmentStepKind,
    ChangeAction,
    CourseNodeKind,
    CoursePacing,
    ProblemKind,
)
from sparkth.plugins.storyboard.lib.exceptions import CourseNotCreated
from sparkth.plugins.storyboard.lib.hooks import COURSE_WRITERS
from sparkth.plugins.storyboard.lib.schemas import (
    AppliedChange,
    CourseChange,
    CourseIdentity,
    NodeSchedule,
    ResolvedAnswer,
    ResolvedAssessmentStep,
    ResolvedAssignmentType,
    ResolvedCourseDetails,
    ResolvedGradeCutoff,
    ResolvedGradingPolicy,
    ResolvedItem,
    ResolvedProblem,
    ResolvedZone,
    SourcedDate,
    SourcedNumber,
    SourcedText,
)
from sparkth.plugins.storyboard.lib.types import CourseFile, CreatedCourse

IDENTITY = CourseIdentity(org="Org", number="N1", run="2027")
KEY = "course-v1:Org+N1+2027"
COURSE_BLOCK = "block-v1:Org+N1+2027+type@course+block@course"
XBLOCK_ENDPOINT = f"api/contentstore/v0/xblock/{KEY}"
GRADING_ENDPOINT = f"api/contentstore/v1/course_grading/{KEY}"
DETAILS_ENDPOINT = f"api/contentstore/v1/course_details/{KEY}"
UPLOAD_ENDPOINT = f"api/contentstore/v0/file_assets/{KEY}"
DIGEST_PATH = "/assets/courseware/v1/" + "a" * 32 + "/asset-v1:Org+N1+2027+type@asset+block@"


@dataclass(frozen=True)
class Request:
    """One request the fake Studio received.

    Attributes:
        method: The HTTP method.
        endpoint: The path the request went to.
        body: The JSON body, or None.
    """

    method: str
    endpoint: str
    body: dict[str, Any] | None


class FakeStudio:
    """A Studio that answers the client's calls by endpoint and records every request.

    Attributes:
        requests: Every request received, in order.
        blocks: The created blocks by locator, each with its category, parent, data and metadata.
        uploads: The names of the uploaded files, in order.
        refuse_create: A category mapped to the error raised when a block of it is created.
        refuse_update: A display name mapped to the error raised when a block of it is written.
        edit_read: A function applied to the data Studio returns for a block, as if Studio had changed it.
        run_error: The error raised when the course run is created.
        lock_error: The error raised when the course is staff-locked.
        close_error: The error raised when the course is taken out of the catalog and closed to enrollment.
        upload_errors: A file name mapped to the error raised when it is uploaded.
        ignored_details: Course-detail fields Studio accepts but does not store.
        grading_reply: The reply to a grading write, or None for the policy that was sent.
        unreadable: A category mapped to the error raised when a block of it is read.
    """

    def __init__(self) -> None:
        self.requests: list[Request] = []
        self.blocks: dict[str, dict[str, Any]] = {}
        self.uploads: list[str] = []
        self.refuse_create: dict[str, Exception] = {}
        self.refuse_update: dict[str, Exception] = {}
        self.edit_read: Callable[[str], str] | None = None
        self.run_error: Exception | None = None
        self.lock_error: Exception | None = None
        self.close_error: Exception | None = None
        self.upload_errors: dict[str, Exception] = {}
        self.ignored_details: set[str] = set()
        self.grading_reply: dict[str, Any] | None = None
        self.unreadable: dict[str, Exception] = {}

    def find(self, method: str, endpoint: str) -> list[Request]:
        """Find the requests of ``method`` that went to ``endpoint``."""
        return [r for r in self.requests if r.method == method and r.endpoint == endpoint]

    def find_creations(self) -> list[Request]:
        """Find the requests that created a block."""
        return self.find("POST", XBLOCK_ENDPOINT)

    def create_draft(self, locator: str) -> BlockDraft:
        """Create the draft Studio holds for ``locator``."""
        block = self.blocks[locator]
        return BlockDraft(locator, block["data"], block["metadata"])

    async def get(self, base_url: str, endpoint: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """Answer a GET."""
        self.requests.append(Request("GET", endpoint, None))
        if endpoint in (DETAILS_ENDPOINT, GRADING_ENDPOINT):
            return self._get_settings_reply(endpoint)
        locator = urllib.parse.unquote(endpoint.rsplit("/", 1)[1])
        block = self.blocks[locator]
        if block["category"] == "drag-and-drop-v2":
            raise LMSRequestError(Method.GET, endpoint, 500, "Internal Server Error")
        if block["category"] in self.unreadable:
            raise self.unreadable[block["category"]]
        data = block["data"].replace('"/static/', f'"{DIGEST_PATH}')
        if self.edit_read is not None:
            data = self.edit_read(data)
        return {"id": locator, "data": data, "metadata": block["metadata"]}

    def _get_settings_reply(self, endpoint: str) -> dict[str, Any]:
        """Get the reply for the course details or the grading policy."""
        if endpoint == DETAILS_ENDPOINT:
            return {"intro_video": None}
        policy = {"graders": [], "grade_cutoffs": {}, "grace_period": {}, "minimum_grade_credit": 0.0}
        return {"course_details": policy, "is_credit_course": False}

    async def post(self, base_url: str, endpoint: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Answer a POST."""
        self.requests.append(Request("POST", endpoint, payload))
        if endpoint == "api/v1/course_runs/":
            return self._create_run(payload)
        if endpoint == XBLOCK_ENDPOINT:
            return self._create_block(endpoint, payload)
        if endpoint == GRADING_ENDPOINT:
            return self.grading_reply or payload
        return {}

    def _create_run(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Create the course run, or fail as Studio does for a run that exists."""
        if self.run_error is not None:
            raise self.run_error
        return {"id": f"course-v1:{payload['org']}+{payload['number']}+{payload['run']}"}

    def _create_block(self, endpoint: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Create a block under its parent, or fail when the category is refused."""
        category = payload["category"]
        if category in self.refuse_create:
            raise self.refuse_create[category]
        locator = f"block-v1:Org+N1+2027+type@{category}+block@b{len(self.blocks)}"
        metadata = {"display_name": payload["display_name"]}
        self.blocks[locator] = {"category": category, "data": "", "metadata": metadata}
        return {"locator": locator}

    async def patch(self, base_url: str, endpoint: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Answer a PATCH, which writes data and metadata."""
        self.requests.append(Request("PATCH", endpoint, payload))
        locator = urllib.parse.unquote(endpoint.rsplit("/", 1)[1])
        settings = payload.get("metadata", {})
        if "visible_to_staff_only" in settings and self.lock_error is not None:
            raise self.lock_error
        if "catalog_visibility" in settings and self.close_error is not None:
            raise self.close_error
        block = self.blocks.setdefault(locator, {"category": "course", "data": "", "metadata": {}})
        name = payload.get("metadata", {}).get("display_name", block["metadata"].get("display_name"))
        if name in self.refuse_update:
            raise self.refuse_update[name]
        block["data"] = payload.get("data", block["data"])
        block["metadata"] = block["metadata"] | payload.get("metadata", {})
        return {"id": locator, "data": payload.get("data"), "metadata": block["metadata"]}

    async def put(self, base_url: str, endpoint: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Answer a PUT."""
        self.requests.append(Request("PUT", endpoint, payload))
        return {key: value for key, value in payload.items() if key not in self.ignored_details}

    async def upload(self, base_url: str, endpoint: str, get_form: Callable[[], Any]) -> dict[str, Any]:
        """Answer an upload with the static path of the file, named after it."""
        form = get_form()
        name = form._fields[0][0]["filename"]
        self.requests.append(Request("UPLOAD", endpoint, None))
        if name in self.upload_errors:
            raise self.upload_errors[name]
        self.uploads.append(name)
        return {"asset": {"portable_url": f"/static/{name}"}}


@pytest.fixture
def studio() -> Generator[FakeStudio, None, None]:
    """Make the writer act for user 1 against a fake Studio, and give the fake."""
    fake = FakeStudio()
    with (
        patch("sparkth.plugins.openedx.course_writer.current_user_id", return_value=1),
        patch("sparkth.plugins.openedx.course_writer.load_plugin_config", AsyncMock(return_value=OPENEDX_CONFIG)),
        patch.object(OpenEdxClient, "get", fake.get),
        patch.object(OpenEdxClient, "post", fake.post),
        patch.object(OpenEdxClient, "patch", fake.patch),
        patch.object(OpenEdxClient, "put", fake.put),
        patch.object(OpenEdxClient, "upload", fake.upload),
    ):
        yield fake


def create_change(kind: CourseNodeKind, node_key: str, parent_key: str | None = None, **fields: Any) -> CourseChange:
    """Create an add change of ``kind``."""
    return CourseChange(action=ChangeAction.ADD, node_key=node_key, kind=kind, parent_key=parent_key, **fields)


def create_outline_changes() -> list[CourseChange]:
    """Create the changes of one section holding one subsection, one unit, a text and a problem."""
    problem = create_problem(ProblemKind.SINGLE_SELECT, [("Light", True, None), ("Dark", False, None)])
    return [
        create_change(CourseNodeKind.SECTION, "s1", title="Plants"),
        create_change(CourseNodeKind.SUBSECTION, "ss1", "s1", title="Leaves"),
        create_change(CourseNodeKind.UNIT, "u1", "ss1", title="Light"),
        create_change(CourseNodeKind.TEXT, "t1", "u1", title="Intro", html="<p>Plants eat light.</p>"),
        create_change(CourseNodeKind.PROBLEM, "p1", "u1", title="Check", problem=problem),
    ]


def create_unit_changes() -> list[CourseChange]:
    """Create the changes of a section holding a subsection holding a unit, where components can be placed."""
    return [
        create_change(CourseNodeKind.SECTION, "s1", title="Plants"),
        create_change(CourseNodeKind.SUBSECTION, "ss1", "s1", title="Leaves"),
        create_change(CourseNodeKind.UNIT, "u1", "ss1", title="Light"),
    ]


def get_statuses(applied: list[AppliedChange]) -> dict[str, AppliedChangeStatus]:
    """Get each change's status by node key."""
    return {a.node_key: a.status for a in applied}


async def test_a_new_course_is_staff_locked(studio: FakeStudio) -> None:
    created = await create_openedx_course(IDENTITY, "Photosynthesis")

    assert created == CreatedCourse(KEY, f"{STUDIO_URL}/course/{KEY}", True)
    run = studio.find("POST", "api/v1/course_runs/")[0]
    assert run.body == {
        "org": "Org",
        "number": "N1",
        "run": "2027",
        "title": "Photosynthesis",
        "pacing_type": "instructor_paced",
    }
    lock = studio.find("PATCH", f"{XBLOCK_ENDPOINT}/{urllib.parse.quote(COURSE_BLOCK, safe='')}")[0]
    assert lock.body == {"metadata": {"visible_to_staff_only": True}}
    close = studio.find("PATCH", f"{XBLOCK_ENDPOINT}/{urllib.parse.quote(COURSE_BLOCK, safe='')}")[1]
    assert close.body == {"metadata": {"catalog_visibility": "none", "invitation_only": True}}


async def test_a_course_whose_lock_is_refused_is_still_reported_as_visible(studio: FakeStudio) -> None:
    studio.lock_error = LMSRequestError(Method.PATCH, "x", 500, "no")

    created = await create_openedx_course(IDENTITY, "Photosynthesis")

    assert created.course_key == KEY
    assert created.hidden_from_learners is False


async def test_a_course_that_stays_in_the_catalog_is_reported_as_visible(studio: FakeStudio) -> None:
    studio.close_error = LMSRequestError(Method.PATCH, "x", 500, "no")

    created = await create_openedx_course(IDENTITY, "Photosynthesis")

    assert created.course_key == KEY
    assert created.hidden_from_learners is False


async def test_a_run_studio_refuses_is_not_created(studio: FakeStudio) -> None:
    studio.run_error = LMSRequestError(Method.POST, "api/v1/course_runs/", 400, "course run exists")

    with pytest.raises(CourseNotCreated, match="course run exists"):
        await create_openedx_course(IDENTITY, "Photosynthesis")

    assert studio.find("PATCH", f"{XBLOCK_ENDPOINT}/{urllib.parse.quote(COURSE_BLOCK, safe='')}") == []


@pytest.mark.parametrize("error", [TimeoutError("timed out"), ValueError("bad reply")])
async def test_a_run_studio_cannot_be_reached_for_is_not_created(studio: FakeStudio, error: Exception) -> None:
    studio.run_error = error

    with pytest.raises(CourseNotCreated, match=str(error)):
        await create_openedx_course(IDENTITY, "Photosynthesis")


async def test_a_reply_without_a_course_id_is_not_created(studio: FakeStudio) -> None:
    with patch.object(OpenEdxClient, "post", AsyncMock(return_value={})):
        with pytest.raises(CourseNotCreated, match="course id"):
            await create_openedx_course(IDENTITY, "Photosynthesis")


async def test_create_changes_build_blocks_in_order_and_publish_nothing(studio: FakeStudio) -> None:
    applied = await apply_openedx_changes(KEY, create_outline_changes(), [])

    assert [a.node_key for a in applied] == ["s1", "ss1", "u1", "t1", "p1"]
    assert all(a.status == AppliedChangeStatus.APPLIED for a in applied)
    locators = {a.node_key: a.locator for a in applied}
    created = studio.find_creations()
    assert [(r.body or {})["category"] for r in created] == ["chapter", "sequential", "vertical", "html", "problem"]
    assert [(r.body or {})["parent_locator"] for r in created] == [
        COURSE_BLOCK,
        locators["s1"],
        locators["ss1"],
        locators["u1"],
        locators["u1"],
    ]
    assert len(studio.requests) > 10
    assert all("publish" not in (r.body or {}) for r in studio.requests)
    for change in applied:
        assert change.locator is not None
        assert change.fingerprint == get_fingerprint(studio.create_draft(change.locator), KEY)


async def test_a_text_is_written_as_raw_html_with_its_title(studio: FakeStudio) -> None:
    changes = [
        *create_unit_changes(),
        create_change(CourseNodeKind.TEXT, "t1", "u1", html="<iframe src='https://www.youtube.com/embed/x'></iframe>"),
    ]

    applied = await apply_openedx_changes(KEY, changes, [])

    text = studio.blocks[applied[3].locator or ""]
    assert text["data"] == "<iframe src='https://www.youtube.com/embed/x'></iframe>"
    assert text["metadata"] == {"display_name": "Text", "editor": "raw"}


async def test_a_problem_is_written_with_its_olx_and_settings(studio: FakeStudio) -> None:
    problem = create_problem(
        ProblemKind.SINGLE_SELECT,
        [("Light", True, None), ("Dark", False, None)],
        weight=SourcedNumber(value=2, source_text="2 points"),
        attempts=SourcedNumber(value=3, source_text="3 tries"),
    )
    changes = [
        *create_unit_changes(),
        create_change(CourseNodeKind.PROBLEM, "p1", "u1", title="Check", problem=problem),
    ]

    applied = await apply_openedx_changes(KEY, changes, [])

    block = studio.blocks[applied[3].locator or ""]
    assert block["data"].startswith("<problem>")
    assert block["metadata"] == {"display_name": "Check", "weight": 2.0, "max_attempts": 3}


async def test_a_unit_discussion_is_written_on_when_asked_and_off_when_not(studio: FakeStudio) -> None:
    changes = [
        *create_unit_changes()[:2],
        create_change(CourseNodeKind.UNIT, "u1", "ss1", title="Light", discussion_enabled=True),
        create_change(CourseNodeKind.UNIT, "u2", "ss1", title="Dark", discussion_enabled=False),
    ]

    applied = await apply_openedx_changes(KEY, changes, [])

    assert get_statuses(applied)["u1"] == AppliedChangeStatus.APPLIED
    assert studio.blocks[applied[2].locator or ""]["metadata"] == {"display_name": "Light", "discussion_enabled": True}
    assert studio.blocks[applied[3].locator or ""]["metadata"] == {"display_name": "Dark", "discussion_enabled": False}


async def test_a_discussion_on_a_node_that_is_not_a_unit_is_refused(studio: FakeStudio) -> None:
    changes = [create_change(CourseNodeKind.SECTION, "s1", title="Plants", discussion_enabled=True)]

    applied = await apply_openedx_changes(KEY, changes, [])

    assert applied[0].status == AppliedChangeStatus.FAILED
    assert "discussion" in (applied[0].message or "")
    assert studio.find_creations() == []


async def test_a_unit_without_components_is_created(studio: FakeStudio) -> None:
    applied = await apply_openedx_changes(KEY, create_unit_changes(), [])

    assert get_statuses(applied) == {
        "s1": AppliedChangeStatus.APPLIED,
        "ss1": AppliedChangeStatus.APPLIED,
        "u1": AppliedChangeStatus.APPLIED,
    }
    assert [(r.body or {})["category"] for r in studio.find_creations()] == ["chapter", "sequential", "vertical"]


async def test_an_input_problem_without_an_answer_is_written_as_html_holding_its_question(
    studio: FakeStudio,
) -> None:
    problem = create_problem(
        ProblemKind.TEXT_INPUT,
        stem_html="<p>Name it.</p>",
        hints_html=["<p>Hint</p>"],
        explanation_html="<p>Why</p>",
    )
    changes = [
        *create_unit_changes(),
        create_change(CourseNodeKind.PROBLEM, "p1", "u1", title="Name", problem=problem),
    ]

    applied = await apply_openedx_changes(KEY, changes, [])

    assert applied[3].status == AppliedChangeStatus.APPLIED
    block = studio.blocks[applied[3].locator or ""]
    assert [(r.body or {})["category"] for r in studio.find_creations()][-1] == "html"
    assert block["data"] == "<p>Name it.</p><p>Hint</p><p>Why</p>"
    assert block["metadata"] == {"display_name": "Name", "editor": "raw"}


async def test_a_problem_written_as_text_logs_the_reason_naming_the_block_and_the_course(
    studio: FakeStudio, caplog: pytest.LogCaptureFixture
) -> None:
    problem = create_problem(ProblemKind.TEXT_INPUT)
    changes = [
        *create_unit_changes(),
        create_change(CourseNodeKind.PROBLEM, "p1", "u1", title="Name", problem=problem),
    ]

    with caplog.at_level(logging.INFO, logger="sparkth.plugins.openedx.course_writer"):
        await apply_openedx_changes(KEY, changes, [])

    assert f"problem p1 of {KEY} is written as text: it has no answer" in caplog.text


async def test_a_problem_written_as_a_problem_logs_no_reason(
    studio: FakeStudio, caplog: pytest.LogCaptureFixture
) -> None:
    """Positive control of the test above: giving one answer is the only difference."""
    problem = create_problem(ProblemKind.TEXT_INPUT, answers=["x"])
    changes = [
        *create_unit_changes(),
        create_change(CourseNodeKind.PROBLEM, "p1", "u1", title="Name", problem=problem),
    ]

    with caplog.at_level(logging.INFO, logger="sparkth.plugins.openedx.course_writer"):
        await apply_openedx_changes(KEY, changes, [])

    assert "is written as text" not in caplog.text


async def test_a_numerical_problem_with_an_answer_that_is_not_a_number_is_written_as_html(
    studio: FakeStudio,
) -> None:
    problem = create_problem(ProblemKind.NUMERICAL_INPUT, answers=["about 5"], stem_html="<p>How many?</p>")
    changes = [
        *create_unit_changes(),
        create_change(CourseNodeKind.PROBLEM, "p1", "u1", title="Count", problem=problem),
    ]

    applied = await apply_openedx_changes(KEY, changes, [])

    assert applied[3].status == AppliedChangeStatus.APPLIED
    assert studio.blocks[applied[3].locator or ""]["data"] == "<p>How many?</p>"
    assert [(r.body or {})["category"] for r in studio.find_creations()][-1] == "html"


async def test_an_input_problem_with_an_answer_is_still_written_as_a_problem(studio: FakeStudio) -> None:
    """Positive control of the test above: giving one answer is the only difference."""
    problem = create_problem(ProblemKind.TEXT_INPUT, answers=["x"])
    changes = [
        *create_unit_changes(),
        create_change(CourseNodeKind.PROBLEM, "p1", "u1", title="Name", problem=problem),
    ]

    await apply_openedx_changes(KEY, changes, [])

    assert [(r.body or {})["category"] for r in studio.find_creations()][-1] == "problem"


async def test_a_past_due_date_and_grading_type_are_written_as_given(studio: FakeStudio) -> None:
    due = SourcedDate(
        value=datetime(2026, 7, 6, 23, 59, tzinfo=timezone(timedelta(hours=5))), source_text="6th July 2026, 11:59 PM"
    )
    schedule = NodeSchedule(due=due, graded_as=SourcedText(value="Graded Quizzes", source_text="Graded Quizzes"))
    policy = ResolvedGradingPolicy(
        assignment_types=[ResolvedAssignmentType(name="Graded Quizzes", weight=100.0)],
        cutoffs=[ResolvedGradeCutoff(label="Pass", minimum=50)],
    )
    changes = [
        create_change(CourseNodeKind.SECTION, "s1", title="Plants"),
        create_change(CourseNodeKind.SUBSECTION, "ss1", "s1", title="Quiz", schedule=schedule),
        create_change(CourseNodeKind.GRADING_POLICY, "grading", grading=policy),
    ]

    applied = await apply_openedx_changes(KEY, changes, [])

    assert all(a.status == AppliedChangeStatus.APPLIED for a in applied)
    assert studio.blocks[applied[1].locator or ""]["metadata"] == {
        "display_name": "Quiz",
        "due": "2026-07-06T18:59:00Z",
        "format": "Graded Quizzes",
        "graded": True,
    }
    graders = (studio.find("POST", GRADING_ENDPOINT)[0].body or {})["graders"]
    assert [(g["type"], g["min_count"]) for g in graders] == [("Graded Quizzes", 1)]


async def test_schedules_set_start_due_and_grading_on_a_subsection(studio: FakeStudio) -> None:
    schedule = NodeSchedule(
        start=create_date(4), due=create_date(11), graded_as=SourcedText(value="Homework", source_text="HW")
    )
    changes = [
        create_change(CourseNodeKind.SECTION, "s1", title="Plants", schedule=NodeSchedule(start=create_date(4))),
        create_change(CourseNodeKind.SUBSECTION, "ss1", "s1", title="Leaves", schedule=schedule),
    ]

    applied = await apply_openedx_changes(KEY, changes, [])

    assert studio.blocks[applied[0].locator or ""]["metadata"] == {
        "display_name": "Plants",
        "start": "2027-01-04T09:00:00Z",
    }
    assert studio.blocks[applied[1].locator or ""]["metadata"] == {
        "display_name": "Leaves",
        "start": "2027-01-04T09:00:00Z",
        "due": "2027-01-11T09:00:00Z",
        "format": "Homework",
        "graded": True,
    }
    assert get_statuses(applied) == {"s1": AppliedChangeStatus.APPLIED, "ss1": AppliedChangeStatus.APPLIED}


async def test_a_section_with_a_due_date_is_not_created_with_it_dropped(studio: FakeStudio) -> None:
    schedule = NodeSchedule(due=create_date(11))

    applied = await apply_openedx_changes(
        KEY, [create_change(CourseNodeKind.SECTION, "s1", title="Plants", schedule=schedule)], []
    )

    assert applied[0].status == AppliedChangeStatus.FAILED
    assert "due" in (applied[0].message or "")
    assert studio.find_creations() == []


async def test_an_image_placeholder_becomes_its_static_path(studio: FakeStudio) -> None:
    file = CourseFile("12.4", "diagram.png", "image/png", b"png")
    changes = [
        *create_unit_changes(),
        create_change(CourseNodeKind.TEXT, "t1", "u1", html=f'<p><img src="{file.placeholder}"></p>', files=["12.4"]),
    ]

    applied = await apply_openedx_changes(KEY, changes, [file])

    assert studio.uploads == ["diagram.png"]
    assert studio.blocks[applied[3].locator or ""]["data"] == '<p><img src="/static/diagram.png"></p>'
    assert applied[3].status == AppliedChangeStatus.APPLIED


async def test_a_placeholder_that_starts_another_is_replaced_by_its_own_path(studio: FakeStudio) -> None:
    short = CourseFile("12.2", "short.png", "image/png", b"a")
    long = CourseFile("12.20", "long.png", "image/png", b"b")
    html = f'<img src="{short.placeholder}"><img src="{long.placeholder}">'
    changes = [
        *create_unit_changes(),
        create_change(CourseNodeKind.TEXT, "t1", "u1", html=html, files=["12.2", "12.20"]),
    ]

    applied = await apply_openedx_changes(KEY, changes, [short, long])

    assert (
        studio.blocks[applied[3].locator or ""]["data"] == '<img src="/static/short.png"><img src="/static/long.png">'
    )


async def test_an_image_with_no_file_fails_its_change_alone(studio: FakeStudio) -> None:
    changes = [
        *create_unit_changes(),
        create_change(CourseNodeKind.TEXT, "t1", "u1", html='<img src="sparkth-file:9.1">', files=["9.1"]),
        create_change(CourseNodeKind.TEXT, "t2", "u1", html="<p>Fine</p>"),
    ]

    applied = await apply_openedx_changes(KEY, changes, [])

    assert get_statuses(applied) == {
        "s1": AppliedChangeStatus.APPLIED,
        "ss1": AppliedChangeStatus.APPLIED,
        "u1": AppliedChangeStatus.APPLIED,
        "t1": AppliedChangeStatus.FAILED,
        "t2": AppliedChangeStatus.APPLIED,
    }
    assert applied[3].message == "An image could not be fetched"
    assert applied[3].locator is None


async def test_a_refused_upload_fails_the_changes_that_use_the_file(studio: FakeStudio) -> None:
    bad = CourseFile("1.1", "bad.png", "image/png", b"a")
    good = CourseFile("1.2", "good.png", "image/png", b"b")
    studio.upload_errors["bad.png"] = LMSRequestError(Method.POST, UPLOAD_ENDPOINT, 413, "too large")
    changes = [
        *create_unit_changes(),
        create_change(CourseNodeKind.TEXT, "t1", "u1", html=f'<img src="{bad.placeholder}">', files=["1.1"]),
        create_change(CourseNodeKind.TEXT, "t2", "u1", html=f'<img src="{good.placeholder}">', files=["1.2"]),
    ]

    applied = await apply_openedx_changes(KEY, changes, [bad, good])

    assert get_statuses(applied)["t1"] == AppliedChangeStatus.FAILED
    assert "too large" in (applied[3].message or "")
    assert get_statuses(applied)["t2"] == AppliedChangeStatus.APPLIED


async def test_a_file_of_a_type_that_may_not_be_served_fails_its_change(studio: FakeStudio) -> None:
    svg = CourseFile("1.1", "x.svg", "image/svg+xml", b"<svg/>")
    changes = [
        *create_unit_changes(),
        create_change(CourseNodeKind.TEXT, "t1", "u1", html=f'<img src="{svg.placeholder}">', files=["1.1"]),
    ]

    applied = await apply_openedx_changes(KEY, changes, [svg])

    assert applied[3].status == AppliedChangeStatus.FAILED
    assert "not an image of a type" in (applied[3].message or "")


async def test_a_block_studio_changed_is_reported_as_differs(studio: FakeStudio) -> None:
    studio.edit_read = lambda data: data.replace("<iframe src='https://x'></iframe>", "")
    changes = [
        *create_unit_changes(),
        create_change(CourseNodeKind.TEXT, "t1", "u1", html="<p>Watch</p><iframe src='https://x'></iframe>"),
        create_change(CourseNodeKind.TEXT, "t2", "u1", html="<p>Read</p>"),
    ]

    applied = await apply_openedx_changes(KEY, changes, [])

    differs = applied[3]
    assert differs.status == AppliedChangeStatus.DIFFERS
    assert differs.message == "Studio changed the html"
    assert differs.locator is not None
    assert differs.fingerprint == get_fingerprint(
        BlockDraft(differs.locator, "<p>Watch</p>", studio.blocks[differs.locator]["metadata"]), KEY
    )
    assert applied[4].status == AppliedChangeStatus.APPLIED


async def test_whitespace_that_studio_collapses_is_not_a_difference(studio: FakeStudio) -> None:
    studio.edit_read = lambda data: data.replace("<p>a  b</p>\n<p>c</p>", "<p>a b</p> <p>c</p>")
    changes = [
        *create_unit_changes(),
        create_change(CourseNodeKind.TEXT, "t1", "u1", html="<p>a  b</p>\n<p>c</p>"),
    ]

    applied = await apply_openedx_changes(KEY, changes, [])

    assert applied[3].status == AppliedChangeStatus.APPLIED


async def test_a_style_attribute_studio_reformats_is_not_a_difference(studio: FakeStudio) -> None:
    sent = '<p style="margin-top: 8pt; margin-bottom: 17pt; line-height: 1.16">a</p>'
    studio.edit_read = lambda data: data.replace(
        'style="margin-top: 8pt; margin-bottom: 17pt; line-height: 1.16"',
        "style='MARGIN-TOP:8pt;margin-bottom : 17pt;line-height:1.16;'",
    )
    changes = [*create_unit_changes(), create_change(CourseNodeKind.TEXT, "t1", "u1", html=sent)]

    applied = await apply_openedx_changes(KEY, changes, [])

    assert applied[3].status == AppliedChangeStatus.APPLIED


async def test_a_style_value_studio_changed_is_a_difference(studio: FakeStudio) -> None:
    studio.edit_read = lambda data: data.replace("margin-top: 8pt", "margin-top: 9pt")
    changes = [
        *create_unit_changes(),
        create_change(CourseNodeKind.TEXT, "t1", "u1", html='<p style="margin-top: 8pt; margin-bottom: 17pt">a</p>'),
    ]

    applied = await apply_openedx_changes(KEY, changes, [])

    assert applied[3].status == AppliedChangeStatus.DIFFERS
    assert applied[3].message == "Studio changed the html"


async def test_a_problem_studio_changed_is_reported_as_differs(studio: FakeStudio) -> None:
    studio.edit_read = lambda data: data.replace("Light", "Lamp")
    changes = [
        *create_unit_changes(),
        create_change(CourseNodeKind.PROBLEM, "p1", "u1", title="Check", problem=create_outline_problem()),
    ]

    applied = await apply_openedx_changes(KEY, changes, [])

    assert applied[3].status == AppliedChangeStatus.DIFFERS
    assert applied[3].message == "Studio changed the problem"


async def test_a_problem_studio_returns_as_broken_xml_is_reported_as_differs(studio: FakeStudio) -> None:
    studio.edit_read = lambda data: data[:-10]
    changes = [
        *create_unit_changes(),
        create_change(CourseNodeKind.PROBLEM, "p1", "u1", title="Check", problem=create_outline_problem()),
    ]

    applied = await apply_openedx_changes(KEY, changes, [])

    assert applied[3].status == AppliedChangeStatus.DIFFERS


async def test_a_setting_studio_changed_is_named_in_the_difference(studio: FakeStudio) -> None:
    changes = [create_change(CourseNodeKind.SECTION, "s1", title="Plants", schedule=NodeSchedule(start=create_date(4)))]
    original = studio.patch

    async def change_start(base_url: str, endpoint: str, payload: dict[str, Any]) -> dict[str, Any]:
        reply = await original(base_url, endpoint, payload)
        for block in studio.blocks.values():
            block["metadata"] = block["metadata"] | {"start": "2030-01-01T00:00:00Z"}
        return reply

    with patch.object(OpenEdxClient, "patch", staticmethod(change_start)):
        applied = await apply_openedx_changes(KEY, changes, [])

    assert applied[0].status == AppliedChangeStatus.DIFFERS
    assert applied[0].message == "Studio changed start"


def create_outline_problem() -> ResolvedProblem:
    """Create a single select problem with the options Light and Dark."""
    return create_problem(ProblemKind.SINGLE_SELECT, [("Light", True, None), ("Dark", False, None)])


async def test_a_refused_block_fails_alone_and_its_children_fail_with_it(studio: FakeStudio) -> None:
    studio.refuse_create["vertical"] = LMSRequestError(Method.POST, XBLOCK_ENDPOINT, 400, "no vertical")
    changes = create_outline_changes() + [
        create_change(CourseNodeKind.SECTION, "s2", title="Roots"),
        create_change(CourseNodeKind.SUBSECTION, "t2", "s2", title="Roots"),
    ]

    applied = await apply_openedx_changes(KEY, changes, [])

    assert get_statuses(applied) == {
        "s1": AppliedChangeStatus.APPLIED,
        "ss1": AppliedChangeStatus.APPLIED,
        "u1": AppliedChangeStatus.FAILED,
        "t1": AppliedChangeStatus.FAILED,
        "p1": AppliedChangeStatus.FAILED,
        "s2": AppliedChangeStatus.APPLIED,
        "t2": AppliedChangeStatus.APPLIED,
    }
    assert "no vertical" in (applied[2].message or "")
    assert applied[3].message == "Its parent was not created"
    assert applied[4].message == "Its parent was not created"


async def test_a_block_whose_write_is_refused_reports_the_block_it_left_behind(studio: FakeStudio) -> None:
    studio.refuse_update["Intro"] = LMSRequestError(Method.PATCH, XBLOCK_ENDPOINT, 400, "bad html")
    changes = [
        *create_unit_changes(),
        create_change(CourseNodeKind.TEXT, "t1", "u1", title="Intro", html="<p>Hi</p>"),
    ]

    applied = await apply_openedx_changes(KEY, changes, [])

    assert applied[3].status == AppliedChangeStatus.FAILED
    assert applied[3].locator in studio.blocks
    assert "bad html" in (applied[3].message or "")
    assert (applied[3].message or "").endswith("; an incomplete html block was left in the course")


async def test_a_parent_created_but_not_written_fails_its_children(studio: FakeStudio) -> None:
    studio.refuse_update["Plants"] = LMSRequestError(Method.PATCH, XBLOCK_ENDPOINT, 400, "bad date")
    changes = [
        create_change(CourseNodeKind.SECTION, "s1", title="Plants", schedule=NodeSchedule(start=create_date(4))),
        create_change(CourseNodeKind.SUBSECTION, "t1", "s1", title="Leaves"),
    ]

    applied = await apply_openedx_changes(KEY, changes, [])

    assert get_statuses(applied) == {"s1": AppliedChangeStatus.FAILED, "t1": AppliedChangeStatus.FAILED}
    assert applied[1].message == "Its parent failed"
    assert len(studio.find_creations()) == 1


async def test_a_change_whose_parent_is_unknown_is_not_created(studio: FakeStudio) -> None:
    applied = await apply_openedx_changes(KEY, [create_change(CourseNodeKind.UNIT, "u1", "nowhere", title="U")], [])

    assert applied[0].status == AppliedChangeStatus.FAILED
    assert applied[0].message == "Its parent was not created"
    assert studio.find_creations() == []


async def test_a_change_with_no_title_where_one_is_needed_fails(studio: FakeStudio) -> None:
    applied = await apply_openedx_changes(KEY, [create_change(CourseNodeKind.SECTION, "s1")], [])

    assert applied[0].status == AppliedChangeStatus.FAILED
    assert studio.find_creations() == []


async def test_a_text_without_html_fails(studio: FakeStudio) -> None:
    changes = [
        *create_unit_changes(),
        create_change(CourseNodeKind.TEXT, "t1", "u1"),
    ]

    applied = await apply_openedx_changes(KEY, changes, [])

    assert applied[3].status == AppliedChangeStatus.FAILED
    assert len(studio.find_creations()) == 3


async def test_a_problem_without_a_spec_fails(studio: FakeStudio) -> None:
    changes = [
        *create_unit_changes(),
        create_change(CourseNodeKind.PROBLEM, "p1", "u1", title="Check"),
    ]

    applied = await apply_openedx_changes(KEY, changes, [])

    assert applied[3].status == AppliedChangeStatus.FAILED


@pytest.mark.parametrize("action", [ChangeAction.UPDATE, ChangeAction.MOVE, ChangeAction.DELETE])
async def test_a_change_that_is_not_an_add_is_refused_not_applied_as_one(
    studio: FakeStudio, action: ChangeAction
) -> None:
    change = CourseChange(action=action, node_key="s1", kind=CourseNodeKind.SECTION, title="Plants", locator="x")

    applied = await apply_openedx_changes(KEY, [change], [])

    assert applied[0].status == AppliedChangeStatus.FAILED
    assert studio.requests == []


async def test_a_problem_that_cannot_be_built_fails_alone_naming_the_block(studio: FakeStudio) -> None:
    bad = create_problem(ProblemKind.DROPDOWN, options=[("'90s", True, None)])
    changes = [
        *create_unit_changes(),
        create_change(CourseNodeKind.PROBLEM, "bad", "u1", title="Count", problem=bad),
        create_change(CourseNodeKind.PROBLEM, "good", "u1", title="Check", problem=create_outline_problem()),
    ]

    applied = await apply_openedx_changes(KEY, changes, [])

    assert get_statuses(applied)["bad"] == AppliedChangeStatus.FAILED
    assert "bad" in (applied[3].message or "")
    assert "apostrophe" in (applied[3].message or "")
    assert get_statuses(applied)["good"] == AppliedChangeStatus.APPLIED
    assert [(r.body or {})["category"] for r in studio.find_creations()] == [
        "chapter",
        "sequential",
        "vertical",
        "problem",
    ]


def create_drag_and_drop_problem(**fields: object) -> ResolvedProblem:
    """Create a drag and drop problem with one zone and one item."""
    return ResolvedProblem.model_validate(
        {
            "kind": ProblemKind.DRAG_AND_DROP,
            "stem_html": "<p>Match each part.</p>",
            "zones": [ResolvedZone(key="z1", title="Leaf")],
            "items": [ResolvedItem(text="Chlorophyll", zone_keys=["z1"])],
            **fields,
        }
    )


async def test_a_drag_and_drop_problem_is_written_with_every_field_and_marked_not_verified(
    studio: FakeStudio,
) -> None:
    problem = create_drag_and_drop_problem(attempts=SourcedNumber(value=2, source_text="2 tries"))
    changes = [
        *create_unit_changes(),
        create_change(CourseNodeKind.PROBLEM, "d1", "u1", title="Match", problem=problem),
    ]

    applied = await apply_openedx_changes(KEY, changes, [])

    fields = get_drag_and_drop_fields(problem)
    expected = {
        "display_name": "Match",
        "question_text": fields.question_text,
        "mode": fields.mode,
        "data": fields.data,
    } | get_problem_metadata(problem)
    locator = applied[3].locator or ""
    assert studio.blocks[locator]["category"] == "drag-and-drop-v2"
    assert studio.blocks[locator]["metadata"] == expected
    assert applied[3].status == AppliedChangeStatus.NOT_VERIFIED
    assert applied[3].message is not None and "not verified" in applied[3].message
    assert applied[3].fingerprint == get_fingerprint(BlockDraft(locator, None, expected), KEY)
    reads = [r for r in studio.find("GET", f"{XBLOCK_ENDPOINT}/{urllib.parse.quote(locator, safe='')}")]
    assert reads == []


async def test_a_drag_and_drop_problem_with_hints_fails_alone(studio: FakeStudio) -> None:
    changes = [
        *create_unit_changes(),
        create_change(
            CourseNodeKind.PROBLEM,
            "d1",
            "u1",
            title="Match",
            problem=create_drag_and_drop_problem(hints_html=["<p>h</p>"]),
        ),
        create_change(CourseNodeKind.PROBLEM, "p1", "u1", title="Check", problem=create_outline_problem()),
    ]

    applied = await apply_openedx_changes(KEY, changes, [])

    assert get_statuses(applied)["d1"] == AppliedChangeStatus.FAILED
    assert "hints" in (applied[3].message or "")
    assert get_statuses(applied)["p1"] == AppliedChangeStatus.APPLIED
    assert [(r.body or {})["category"] for r in studio.find_creations()] == [
        "chapter",
        "sequential",
        "vertical",
        "problem",
    ]


async def test_a_graded_subsection_counts_towards_its_assignment_type(studio: FakeStudio) -> None:
    graded = {"Homework": ["ss1", "ss2"], "Exam": ["ss3"]}
    changes = [create_change(CourseNodeKind.SECTION, "s1", title="Plants")]
    for kind, keys in graded.items():
        for key in keys:
            schedule = NodeSchedule(graded_as=SourcedText(value=kind, source_text=kind))
            changes.append(create_change(CourseNodeKind.SUBSECTION, key, "s1", title=key, schedule=schedule))
    changes.append(create_change(CourseNodeKind.SUBSECTION, "ss4", "s1", title="Ungraded"))
    policy = ResolvedGradingPolicy(
        assignment_types=[
            ResolvedAssignmentType(name="Homework", weight=40.0, drop_count=1),
            ResolvedAssignmentType(name="Exam", weight=60.0),
        ],
        cutoffs=[ResolvedGradeCutoff(label="Pass", minimum=50), ResolvedGradeCutoff(label="A", minimum=90)],
    )
    changes.append(create_change(CourseNodeKind.GRADING_POLICY, "grading", grading=policy))

    applied = await apply_openedx_changes(KEY, changes, [])

    assert all(a.status == AppliedChangeStatus.APPLIED for a in applied)
    body = studio.find("POST", GRADING_ENDPOINT)[0].body or {}
    graders = {g["type"]: g for g in body["graders"]}
    assert (graders["Homework"]["min_count"], graders["Homework"]["drop_count"], graders["Homework"]["weight"]) == (
        2,
        1,
        40,
    )
    assert (graders["Exam"]["min_count"], graders["Exam"]["weight"]) == (1, 60)
    assert body["grade_cutoffs"] == {"Pass": 0.5, "A": 0.9}
    assert applied[-1].locator is None


async def test_a_grading_policy_written_alone_takes_the_graded_counts_it_carries(studio: FakeStudio) -> None:
    policy = ResolvedGradingPolicy(
        assignment_types=[
            ResolvedAssignmentType(name="Homework", weight=40.0, graded_count=3),
            ResolvedAssignmentType(name="Exam", weight=60.0, graded_count=2),
        ],
        cutoffs=[ResolvedGradeCutoff(label="Pass", minimum=50)],
    )
    changes = [create_change(CourseNodeKind.GRADING_POLICY, "grading", grading=policy)]

    applied = await apply_openedx_changes(KEY, changes, [])

    assert applied[0].status == AppliedChangeStatus.APPLIED
    graders = (studio.find("POST", GRADING_ENDPOINT)[0].body or {})["graders"]
    assert [(g["type"], g["min_count"]) for g in graders] == [("Homework", 3), ("Exam", 2)]


async def test_a_graded_count_the_policy_carries_wins_over_the_subsections_of_the_call(studio: FakeStudio) -> None:
    schedule = NodeSchedule(graded_as=SourcedText(value="Homework", source_text="Homework"))
    policy = ResolvedGradingPolicy(
        assignment_types=[ResolvedAssignmentType(name="Homework", weight=100.0, graded_count=5)],
        cutoffs=[ResolvedGradeCutoff(label="Pass", minimum=50)],
    )
    changes = [
        create_change(CourseNodeKind.SECTION, "s1", title="Plants"),
        create_change(CourseNodeKind.SUBSECTION, "ss1", "s1", title="Quiz", schedule=schedule),
        create_change(CourseNodeKind.GRADING_POLICY, "grading", grading=policy),
    ]

    await apply_openedx_changes(KEY, changes, [])

    graders = (studio.find("POST", GRADING_ENDPOINT)[0].body or {})["graders"]
    assert [(g["type"], g["min_count"]) for g in graders] == [("Homework", 5)]


async def test_a_grading_policy_without_graded_counts_counts_the_subsections_of_the_call(studio: FakeStudio) -> None:
    schedule = NodeSchedule(graded_as=SourcedText(value="Homework", source_text="Homework"))
    policy = ResolvedGradingPolicy(
        assignment_types=[ResolvedAssignmentType(name="Homework", weight=100.0)],
        cutoffs=[ResolvedGradeCutoff(label="Pass", minimum=50)],
    )
    changes = [
        create_change(CourseNodeKind.SECTION, "s1", title="Plants"),
        create_change(CourseNodeKind.SUBSECTION, "ss1", "s1", title="Quiz", schedule=schedule),
        create_change(CourseNodeKind.SUBSECTION, "ss2", "s1", title="Quiz 2", schedule=schedule),
        create_change(CourseNodeKind.GRADING_POLICY, "grading", grading=policy),
    ]

    await apply_openedx_changes(KEY, changes, [])

    graders = (studio.find("POST", GRADING_ENDPOINT)[0].body or {})["graders"]
    assert [(g["type"], g["min_count"]) for g in graders] == [("Homework", 2)]


async def test_a_grading_policy_studio_cannot_use_fails_its_change_alone(studio: FakeStudio) -> None:
    policy = ResolvedGradingPolicy(
        assignment_types=[ResolvedAssignmentType(name="Homework", weight=100.0)],
        cutoffs=[ResolvedGradeCutoff(label="Pass", minimum=50)],
    )
    changes = [
        create_change(CourseNodeKind.SECTION, "s1", title="Plants"),
        create_change(CourseNodeKind.GRADING_POLICY, "grading", grading=policy),
    ]

    applied = await apply_openedx_changes(KEY, changes, [])

    assert applied[0].status == AppliedChangeStatus.APPLIED
    assert applied[1].status == AppliedChangeStatus.FAILED
    assert "Homework" in (applied[1].message or "")
    assert studio.find("POST", GRADING_ENDPOINT) == []


async def test_course_details_send_only_the_values_set(studio: FakeStudio) -> None:
    details = ResolvedCourseDetails(
        start=create_date(4),
        short_description="Plants",
        language=SourcedText(value="EN", source_text="English"),
        pacing=CoursePacing.SELF_PACED,
    )

    applied = await apply_openedx_changes(
        KEY, [create_change(CourseNodeKind.COURSE_DETAILS, "details", course_details=details)], []
    )

    assert applied[0].status == AppliedChangeStatus.APPLIED
    assert studio.find("PUT", DETAILS_ENDPOINT)[0].body == {
        "intro_video": None,
        "start_date": "2027-01-04T09:00:00Z",
        "short_description": "Plants",
        "language": "en",
        "self_paced": True,
    }


async def test_every_course_detail_is_sent_under_studios_name(studio: FakeStudio) -> None:
    details = ResolvedCourseDetails(
        start=create_date(4),
        end=create_date(30),
        enrollment_start=create_date(1),
        enrollment_end=create_date(3),
        short_description="Plants",
        overview_html="<p>Overview</p>",
        effort=SourcedText(value="2 hours", source_text="2h"),
        language=SourcedText(value="Fr", source_text="French"),
        pacing=CoursePacing.INSTRUCTOR_PACED,
    )

    await apply_openedx_changes(
        KEY, [create_change(CourseNodeKind.COURSE_DETAILS, "details", course_details=details)], []
    )

    assert studio.find("PUT", DETAILS_ENDPOINT)[0].body == {
        "intro_video": None,
        "start_date": "2027-01-04T09:00:00Z",
        "end_date": "2027-01-30T09:00:00Z",
        "enrollment_start": "2027-01-01T09:00:00Z",
        "enrollment_end": "2027-01-03T09:00:00Z",
        "short_description": "Plants",
        "overview": "<p>Overview</p>",
        "effort": "2 hours",
        "language": "fr",
        "self_paced": False,
    }


async def test_course_details_with_nothing_set_send_nothing(studio: FakeStudio) -> None:
    changes = [create_change(CourseNodeKind.COURSE_DETAILS, "details", course_details=ResolvedCourseDetails())]

    applied = await apply_openedx_changes(KEY, changes, [])

    assert applied[0].status == AppliedChangeStatus.APPLIED
    assert studio.requests == []


async def test_settings_that_are_not_stored_fail_every_change(studio: FakeStudio) -> None:
    unconfigured = AsyncMock(side_effect=PluginNotConfiguredError("Open edX"))
    with patch("sparkth.plugins.openedx.course_writer.load_plugin_config", unconfigured):
        applied = await apply_openedx_changes(KEY, create_outline_changes(), [])

    assert all(a.status == AppliedChangeStatus.FAILED for a in applied)
    assert [a.node_key for a in applied] == ["s1", "ss1", "u1", "t1", "p1"]
    assert studio.requests == []


def test_the_plugin_registers_the_open_edx_course_writer() -> None:
    plugin = OpenEdxPlugin()

    registered = [writer for owner, writer in COURSE_WRITERS.iter_items() if owner is plugin]

    assert registered == [OPENEDX_COURSE_WRITER]
    assert OPENEDX_COURSE_WRITER.name == OPENEDX_PLUGIN_NAME
    assert OPENEDX_COURSE_WRITER.create_course is create_openedx_course
    assert OPENEDX_COURSE_WRITER.apply_changes is apply_openedx_changes


def test_the_writer_builds_open_responses() -> None:
    """FC5: the writer declares every kind it builds, so the check lets an open response through."""
    assert OPENEDX_COURSE_WRITER.problem_kinds == OPENEDX_PROBLEM_KINDS
    assert OPENEDX_PROBLEM_KINDS == frozenset(ProblemKind)


def test_the_course_writer_says_why_a_numerical_problem_with_a_bad_tolerance_cannot_be_graded() -> None:
    """FC2: the check asks the writer, so a problem the writer turns into text is never turned silently."""
    problem = ResolvedProblem(
        kind=ProblemKind.NUMERICAL_INPUT,
        stem_html="<p>How many?</p>",
        answers=[ResolvedAnswer(text="42")],
        tolerance="a little",
    )

    reason = OPENEDX_COURSE_WRITER.get_ungradable_reason_or_none(problem)

    assert reason is not None and "a little" in reason


def test_the_course_writer_has_no_reason_for_a_problem_it_can_grade() -> None:
    problem = ResolvedProblem(
        kind=ProblemKind.NUMERICAL_INPUT,
        stem_html="<p>How many?</p>",
        answers=[ResolvedAnswer(text="42")],
        tolerance="5%",
    )

    assert OPENEDX_COURSE_WRITER.get_ungradable_reason_or_none(problem) is None


async def test_a_block_written_but_not_readable_says_so_and_leaves_no_incomplete_block(studio: FakeStudio) -> None:
    studio.unreadable["html"] = LMSRequestError(Method.GET, XBLOCK_ENDPOINT, 502, "bad reply")
    changes = [*create_unit_changes(), create_change(CourseNodeKind.TEXT, "t1", "u1", html="<p>Hi</p>")]

    applied = await apply_openedx_changes(KEY, changes, [])

    assert applied[3].status == AppliedChangeStatus.FAILED
    assert (applied[3].message or "").startswith("Written, but Studio could not read it back: ")
    assert "incomplete" not in (applied[3].message or "")
    assert applied[3].locator in studio.blocks


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        (
            [
                create_change(CourseNodeKind.SECTION, "s1", title="A"),
                create_change(CourseNodeKind.UNIT, "x", "s1", title="U"),
            ],
            "A unit cannot be placed in a section",
        ),
        ([create_change(CourseNodeKind.SUBSECTION, "x", title="S")], "A subsection cannot be placed in the course"),
        (
            [
                create_change(CourseNodeKind.SECTION, "s1", title="A"),
                create_change(CourseNodeKind.SECTION, "x", "s1", title="B"),
            ],
            "A section cannot be placed in a section",
        ),
        (
            [
                create_change(CourseNodeKind.SECTION, "s1", title="A"),
                create_change(CourseNodeKind.TEXT, "x", "s1", html="<p/>"),
            ],
            "A text cannot be placed in a section",
        ),
        ([create_change(CourseNodeKind.TEXT, "x", html="<p/>")], "A text cannot be placed in the course"),
        (
            [
                create_change(CourseNodeKind.SECTION, "s1", title="A"),
                create_change(CourseNodeKind.SUBSECTION, "ss1", "s1", title="S"),
                create_change(CourseNodeKind.PROBLEM, "x", "ss1", title="P"),
            ],
            "A problem cannot be placed in a subsection",
        ),
    ],
)
async def test_a_block_is_refused_under_a_parent_of_the_wrong_kind(
    studio: FakeStudio, changes: list[CourseChange], message: str
) -> None:
    applied = await apply_openedx_changes(KEY, changes, [])

    assert applied[-1].node_key == "x"
    assert applied[-1].status == AppliedChangeStatus.FAILED
    assert applied[-1].message == message
    assert len(studio.find_creations()) == len(changes) - 1


@pytest.mark.parametrize(
    ("kind", "options", "category"),
    [(ProblemKind.SINGLE_SELECT, [("Light", True, None)], "problem"), (ProblemKind.TEXT_INPUT, [], "html")],
    ids=["written-as-a-problem", "written-as-text"],
)
async def test_an_image_in_a_problem_becomes_its_static_path(
    studio: FakeStudio, kind: ProblemKind, options: list[tuple[str, bool, str | None]], category: str
) -> None:
    file = CourseFile("12.4", "diagram.png", "image/png", b"png")
    problem = create_problem(kind, options, stem_html=f'<p><img src="{file.placeholder}"/></p>')
    changes = [
        *create_unit_changes(),
        create_change(CourseNodeKind.PROBLEM, "p1", "u1", title="Check", problem=problem, files=["12.4"]),
    ]

    applied = await apply_openedx_changes(KEY, changes, [file])

    data = studio.blocks[applied[3].locator or ""]["data"]
    assert "/static/diagram.png" in data
    assert "sparkth-file" not in data
    assert applied[3].status == AppliedChangeStatus.APPLIED
    assert [(r.body or {})["category"] for r in studio.find_creations()][-1] == category


@pytest.mark.parametrize("kind", [CourseNodeKind.TEXT, CourseNodeKind.PROBLEM])
async def test_a_placeholder_that_is_not_listed_fails_the_change_naming_it(
    studio: FakeStudio, kind: CourseNodeKind
) -> None:
    html = '<p><img src="sparkth-file:12.9"/></p>'
    fields: dict[str, Any] = (
        {"html": html}
        if kind == CourseNodeKind.TEXT
        else {"problem": create_problem(ProblemKind.SINGLE_SELECT, [("A", True, None)], stem_html=html)}
    )
    changes = [*create_unit_changes(), create_change(kind, "c1", "u1", title="C", **fields)]

    applied = await apply_openedx_changes(KEY, changes, [])

    assert applied[3].status == AppliedChangeStatus.FAILED
    assert "12.9" in (applied[3].message or "")
    assert len(studio.find_creations()) == 3


async def test_a_drag_and_drop_problem_with_an_image_placeholder_fails(studio: FakeStudio) -> None:
    file = CourseFile("12.4", "diagram.png", "image/png", b"png")
    problem = create_drag_and_drop_problem(stem_html=f'<p><img src="{file.placeholder}"/></p>')
    changes = [
        *create_unit_changes(),
        create_change(CourseNodeKind.PROBLEM, "d1", "u1", title="M", problem=problem, files=["12.4"]),
    ]

    applied = await apply_openedx_changes(KEY, changes, [file])

    assert applied[3].status == AppliedChangeStatus.FAILED
    assert "drag and drop" in (applied[3].message or "")
    assert len(studio.find_creations()) == 3


async def test_a_course_detail_studio_does_not_store_is_reported_as_differs(studio: FakeStudio) -> None:
    studio.ignored_details = {"self_paced"}
    details = ResolvedCourseDetails(start=create_date(4), pacing=CoursePacing.SELF_PACED)

    applied = await apply_openedx_changes(
        KEY, [create_change(CourseNodeKind.COURSE_DETAILS, "details", course_details=details)], []
    )

    assert applied[0].status == AppliedChangeStatus.DIFFERS
    assert applied[0].message == "Studio changed self_paced"


async def test_a_grading_policy_studio_changed_is_reported_as_differs(studio: FakeStudio) -> None:
    studio.grading_reply = {"course_details": {"graders": [], "grade_cutoffs": {"Pass": 0.4}}}
    policy = ResolvedGradingPolicy(
        assignment_types=[ResolvedAssignmentType(name="Homework", weight=100.0)],
        cutoffs=[ResolvedGradeCutoff(label="Pass", minimum=50)],
    )
    changes = [
        *create_unit_changes(),
        create_change(
            CourseNodeKind.SUBSECTION,
            "ss2",
            "s1",
            title="HW",
            schedule=NodeSchedule(graded_as=SourcedText(value="Homework", source_text="hw")),
        ),
        create_change(CourseNodeKind.GRADING_POLICY, "grading", grading=policy),
    ]

    applied = await apply_openedx_changes(KEY, changes, [])

    assert applied[-1].status == AppliedChangeStatus.DIFFERS
    assert applied[-1].message == "Studio changed graders and grade_cutoffs"


async def test_a_drag_and_drop_placeholder_with_no_listed_file_fails_naming_it(studio: FakeStudio) -> None:
    problem = create_drag_and_drop_problem(stem_html='<p><img src="sparkth-file:12.9"/></p>')
    changes = [*create_unit_changes(), create_change(CourseNodeKind.PROBLEM, "d1", "u1", title="M", problem=problem)]

    applied = await apply_openedx_changes(KEY, changes, [])

    assert applied[3].status == AppliedChangeStatus.FAILED
    assert "12.9" in (applied[3].message or "")
    assert len(studio.find_creations()) == 3


async def test_a_grader_studio_stored_with_another_weight_is_reported_as_differs(studio: FakeStudio) -> None:
    stored = {"type": "Homework", "min_count": 1, "drop_count": 0, "weight": 50}
    studio.grading_reply = {"graders": [stored], "grade_cutoffs": {"Pass": 0.5}}
    policy = ResolvedGradingPolicy(
        assignment_types=[ResolvedAssignmentType(name="Homework", weight=100.0)],
        cutoffs=[ResolvedGradeCutoff(label="Pass", minimum=50)],
    )
    schedule = NodeSchedule(graded_as=SourcedText(value="Homework", source_text="hw"))
    changes = [
        *create_unit_changes(),
        create_change(CourseNodeKind.SUBSECTION, "ss2", "s1", title="HW", schedule=schedule),
        create_change(CourseNodeKind.GRADING_POLICY, "grading", grading=policy),
    ]

    applied = await apply_openedx_changes(KEY, changes, [])

    assert applied[-1].message == "Studio changed graders"


def create_unit_changes_with(problem: ResolvedProblem, title: str = "Notebook") -> list[CourseChange]:
    """Create the unit changes followed by one problem change holding ``problem``."""
    return [*create_unit_changes(), create_change(CourseNodeKind.PROBLEM, "o1", "u1", title=title, problem=problem)]


async def test_an_open_response_is_written_as_an_openassessment_block(studio: FakeStudio) -> None:
    """FC5, FC8: one openassessment block with its fields in one request, nothing published, not verified."""
    problem = create_open_response_problem()

    applied = await apply_openedx_changes(KEY, create_unit_changes_with(problem), [])

    expected = get_open_response_metadata(problem, "Notebook")
    locator = applied[3].locator or ""
    assert [(r.body or {})["category"] for r in studio.find_creations()][-1] == "openassessment"
    patches = studio.find("PATCH", f"{XBLOCK_ENDPOINT}/{urllib.parse.quote(locator, safe='')}")
    assert [r.body for r in patches] == [{"metadata": expected, "nullout": ["submission_start"]}]
    assert studio.blocks[locator]["metadata"] == expected
    assert all("publish" not in (r.body or {}) for r in studio.requests)
    assert applied[3].status == AppliedChangeStatus.NOT_VERIFIED
    cleared = expected | {"submission_start": None}
    assert applied[3].fingerprint == get_fingerprint(BlockDraft(locator, None, cleared), KEY)
    assert studio.find("GET", f"{XBLOCK_ENDPOINT}/{urllib.parse.quote(locator, safe='')}") == []


@pytest.mark.parametrize(
    ("start", "due", "cleared"),
    [
        (None, None, ["submission_start", "submission_due"]),
        (None, create_date(10), ["submission_start"]),
        (create_date(2), create_date(10), None),
    ],
)
async def test_the_submission_dates_an_open_response_does_not_set_are_cleared(
    studio: FakeStudio, start: SourcedDate | None, due: SourcedDate | None, cleared: list[str] | None
) -> None:
    """FC7: ORA's own defaults are the dates 2001-01-01 and 2029-01-01, so an unset date is nulled out, not omitted."""
    problem = create_open_response_problem(submission_start=start, submission_due=due)

    applied = await apply_openedx_changes(KEY, create_unit_changes_with(problem), [])

    locator = applied[3].locator or ""
    (patch_request,) = studio.find("PATCH", f"{XBLOCK_ENDPOINT}/{urllib.parse.quote(locator, safe='')}")
    expected = {"metadata": get_open_response_metadata(problem, "Notebook")}
    assert patch_request.body == (expected if cleared is None else expected | {"nullout": cleared})


@pytest.mark.parametrize(
    ("submission_due", "nulled"),
    [(None, {"submission_start": None, "submission_due": None}), (create_date(10), {"submission_start": None})],
)
async def test_the_fingerprint_of_an_open_response_includes_the_dates_it_clears(
    studio: FakeStudio, submission_due: SourcedDate | None, nulled: dict[str, None]
) -> None:
    """A block that clears a submission date is not the block that leaves it at ORA's default."""
    problem = create_open_response_problem(submission_due=submission_due)

    applied = await apply_openedx_changes(KEY, create_unit_changes_with(problem), [])

    sent = get_open_response_metadata(problem, "Notebook")
    assert applied[3].fingerprint == get_fingerprint(BlockDraft(applied[3].locator or "", None, sent | nulled), KEY)


async def test_an_open_response_image_becomes_its_static_path(studio: FakeStudio) -> None:
    """FC1: an image in the prompt is written as the static path of its uploaded file."""
    file = CourseFile("12.4", "diagram.png", "image/png", b"png")
    problem = create_open_response_problem().model_copy(update={"stem_html": f'<p><img src="{file.placeholder}"/></p>'})
    change = create_change(CourseNodeKind.PROBLEM, "o1", "u1", title="Notebook", problem=problem, files=["12.4"])

    applied = await apply_openedx_changes(KEY, [*create_unit_changes(), change], [file])

    sent = studio.blocks[applied[3].locator or ""]["metadata"]["prompt"]
    assert json.loads(sent) == [{"description": '<p><img src="/static/diagram.png"/></p>'}]


async def test_a_refused_open_response_fails_its_change_alone(studio: FakeStudio) -> None:
    """Review Focus 3: dates ORA would break on fail the change, and the next change is still written."""
    steps = [ResolvedAssessmentStep(kind=AssessmentStepKind.SELF, start=create_date(20), due=create_date(15))]
    refused = create_open_response_problem(steps=steps, submission_due=None)
    changes = [
        *create_unit_changes_with(refused),
        create_change(CourseNodeKind.PROBLEM, "p1", "u1", title="Check", problem=create_outline_problem()),
    ]

    applied = await apply_openedx_changes(KEY, changes, [])

    assert get_statuses(applied)["o1"] == AppliedChangeStatus.FAILED
    assert "o1" in (applied[3].message or "") and "start before" in (applied[3].message or "")
    assert get_statuses(applied)["p1"] == AppliedChangeStatus.APPLIED
    assert [(r.body or {})["category"] for r in studio.find_creations()] == [
        "chapter",
        "sequential",
        "vertical",
        "problem",
    ]
