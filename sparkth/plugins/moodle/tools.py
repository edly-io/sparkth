"""Moodle MCP tools, including the settings check, LMS vocabulary, course, section, page and quiz management."""

import logging
from typing import Any

from sparkth.lib.exceptions import AuthenticationError, LMSRequestError
from sparkth.lib.mcp.hooks import Tool
from sparkth.lib.plugins import load_plugin_config
from sparkth.plugins.moodle.client import MoodleClient
from sparkth.plugins.moodle.config import MoodleConfig
from sparkth.plugins.moodle.constants import MOODLE_MALFORMED_RESPONSE_STATUS_CODE, MOODLE_PLUGIN_NAME
from sparkth.plugins.moodle.schemas import (
    CoursePayload,
    PagePayload,
    QuizPayload,
    SectionPayload,
)

logger = logging.getLogger(__name__)


def _lms_error(e: LMSRequestError | AuthenticationError, operation: str) -> dict[str, Any]:
    logger.warning("moodle %s failed with status %s: %s", operation, e.status_code, e.message)
    return {"error": {"status_code": e.status_code, "message": e.message}}


def _malformed_response_error(e: ValueError | KeyError | IndexError, operation: str) -> dict[str, Any]:
    logger.warning(
        "moodle %s returned a malformed response (status_code=%s): %s",
        operation,
        MOODLE_MALFORMED_RESPONSE_STATUS_CODE,
        e,
    )
    return {"error": {"status_code": MOODLE_MALFORMED_RESPONSE_STATUS_CODE, "message": str(e)}}


async def _single_call(wsfunction: str, params: dict[str, Any]) -> dict[str, Any]:
    """Run a tool that is one web service call, mapping both failure modes to an error dict.

    The tools whose whole body is a single ``call_dict`` share this; the ones that chain
    calls keep their own bodies, because the operation an error is reported under changes
    partway through.
    """
    config = await load_plugin_config(MOODLE_PLUGIN_NAME, MoodleConfig)
    try:
        async with MoodleClient(config) as client:
            return await client.call_dict(wsfunction, params)
    except (LMSRequestError, AuthenticationError) as e:
        return _lms_error(e, wsfunction)
    except ValueError as e:
        return _malformed_response_error(e, wsfunction)


async def moodle_check_settings() -> dict[str, Any]:
    """Check that the user's stored Moodle settings work.

    Call this to learn whether Moodle is set up for the user. Never ask the user for their Moodle
    credentials, and never accept them in the chat. Returns the site name plus the token user's
    username and ``userid``.
    """
    wsfunction = "core_webservice_get_site_info"
    config = await load_plugin_config(MOODLE_PLUGIN_NAME, MoodleConfig)
    try:
        async with MoodleClient(config) as client:
            info = await client.call_dict(wsfunction)
        return {
            "sitename": info.get("sitename"),
            "username": info.get("username"),
            "userid": info.get("userid"),
        }
    except (LMSRequestError, AuthenticationError) as e:
        return _lms_error(e, wsfunction)
    except ValueError as e:
        return _malformed_response_error(e, wsfunction)


async def moodle_list_courses() -> dict[str, Any]:
    """List the courses the token's user is enrolled in, to pick an existing one to add to.

    ``moodle_create_course`` enrols its caller as the new course's creator, so a course
    it just created normally appears here too. To add content to a course you just
    created, use the ``id`` returned by ``moodle_create_course`` directly rather than
    looking it up with this tool.
    """
    wsfunction = "core_webservice_get_site_info"
    config = await load_plugin_config(MOODLE_PLUGIN_NAME, MoodleConfig)
    try:
        async with MoodleClient(config) as client:
            info = await client.call_dict(wsfunction)
            userid = info["userid"]
            wsfunction = "core_enrol_get_users_courses"
            courses = await client.call_list(wsfunction, {"userid": userid})
        return {"courses": courses}
    except (LMSRequestError, AuthenticationError) as e:
        return _lms_error(e, wsfunction)
    except (ValueError, KeyError) as e:
        return _malformed_response_error(e, wsfunction)


async def _enrol_creator(client: MoodleClient, wsfunction: str, courseid: int) -> bool:
    """Enrol the token's user into a just-created course; a failure here never fails it.

    The course already exists by the time this runs, so an enrolment failure is
    logged and reported through the return value rather than raised.
    """
    try:
        result = await client.call_dict(wsfunction, {"courseid": courseid})
        return bool(result.get("enrolled", False))
    except (LMSRequestError, AuthenticationError) as e:
        _lms_error(e, wsfunction)
        return False
    except ValueError as e:
        _malformed_response_error(e, wsfunction)
        return False


async def moodle_create_course(payload: CoursePayload) -> dict[str, Any]:
    """Create a new course on Moodle and enrol the token's user as its creator.

    Sections are not pre-allocated here: ``numsections`` is deliberately unset so
    that ``moodle_create_section`` is the only thing that creates sections.

    Creating a course over web services does not enrol the creator, unlike Moodle's
    own UI, so the local_sparkth companion plugin is called immediately after to
    enrol the token's user. See ``_enrol_creator`` for why that call cannot fail
    course creation.
    """
    wsfunction = "core_course_create_courses"
    course = {
        "fullname": payload.fullname,
        "shortname": payload.shortname,
        "categoryid": payload.categoryid,
        "summary": payload.summary,
        "summaryformat": 1,
        "format": "topics",
        "lang": payload.lang or None,
    }
    config = await load_plugin_config(MOODLE_PLUGIN_NAME, MoodleConfig)
    try:
        async with MoodleClient(config) as client:
            created = await client.call_list(wsfunction, {"courses": [course]})
            course_data = created[0]
            wsfunction = "local_sparkth_enrol_creator"
            enrolled = await _enrol_creator(client, wsfunction, course_data["id"])
        return {"course": course_data, "enrolled": enrolled}
    except (LMSRequestError, AuthenticationError) as e:
        return _lms_error(e, wsfunction)
    except (ValueError, IndexError, KeyError) as e:
        return _malformed_response_error(e, wsfunction)


async def moodle_create_section(payload: SectionPayload) -> dict[str, Any]:
    """Append a section to a Moodle course and set its name and summary.

    Requires the local_sparkth companion plugin installed on the target Moodle.
    """
    params = {
        "courseid": payload.courseid,
        "name": payload.name,
        "summary": payload.summary,
    }
    return await _single_call("local_sparkth_create_section", params)


async def moodle_create_page(payload: PagePayload) -> dict[str, Any]:
    """Create a Page activity carrying lesson HTML in a Moodle course section.

    Requires the local_sparkth companion plugin installed on the target Moodle.
    """
    params = {
        "courseid": payload.courseid,
        "sectionnum": payload.sectionnum,
        "name": payload.name,
        "content": payload.content,
        "intro": payload.intro,
    }
    return await _single_call("local_sparkth_create_page", params)


async def moodle_create_quiz(payload: QuizPayload) -> dict[str, Any]:
    """Create a Quiz activity with its questions in a Moodle course section.

    Supports multichoice and truefalse questions. Requires the local_sparkth
    plugin on the target Moodle.
    """
    params = {
        "courseid": payload.courseid,
        "sectionnum": payload.sectionnum,
        "name": payload.name,
        "intro": payload.intro,
        "questions": [question.model_dump(mode="json") for question in payload.questions],
    }
    return await _single_call("local_sparkth_create_quiz", params)


# The plugin's MCP tools, in the order they are offered.
MOODLE_TOOLS = [
    Tool(moodle_check_settings, category="moodle-settings"),
    Tool(moodle_list_courses, category="moodle-courses"),
    Tool(moodle_create_course, category="moodle-courses", approval_required=True),
    Tool(moodle_create_section, category="moodle-content"),
    Tool(moodle_create_page, category="moodle-content"),
    Tool(moodle_create_quiz, category="moodle-content"),
]
