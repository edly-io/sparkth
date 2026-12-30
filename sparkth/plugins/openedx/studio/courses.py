"""Studio requests that create and change courses."""

from typing import Any

import aiohttp

from sparkth.lib.exceptions import AuthenticationError, LMSRequestError
from sparkth.lib.log import get_logger
from sparkth.plugins.openedx.client import OpenEdxClient
from sparkth.plugins.openedx.studio.blocks import _xblock_endpoint

logger = get_logger(__name__)

COURSE_RUNS_ENDPOINT = "api/v1/course_runs/"

# The three settings that keep a course private: the staff lock hides its content, ``catalog_visibility``
# hides its catalog entry and its About page, and ``invitation_only`` closes enrollment.
PRIVATE_COURSE_SETTINGS: dict[str, Any] = {
    "visible_to_staff_only": True,
    "catalog_visibility": "none",
    "invitation_only": True,
}

# The same three settings as a published course holds them: open to staff and learners, listed, open to enroll.
OPEN_COURSE_SETTINGS: dict[str, Any] = {
    "visible_to_staff_only": False,
    "catalog_visibility": "both",
    "invitation_only": False,
}


async def create_course_run(client: OpenEdxClient, course_data: dict[str, Any]) -> dict[str, Any]:
    """Create a course run in Studio and return Studio's description of it."""
    return await client.post(client.studio_url, COURSE_RUNS_ENDPOINT, course_data)


async def update_course_details(client: OpenEdxClient, course_id: str, fields: dict[str, Any]) -> dict[str, Any]:
    """Change the given details of an existing course and return Studio's reply.

    The course-details endpoint is a ``PUT`` rather than a ``PATCH``, so the current details are
    read first and written back with only ``fields`` replaced; a partial body would clear every
    other detail.

    Runs on the caller's open ``client``, which sends the calls to Studio, so a second client
    and its connection pool are never needed.
    """
    endpoint = f"api/contentstore/v1/course_details/{course_id}"
    details = await client.get(client.studio_url, endpoint)
    details.update(fields)
    return await client.put(client.studio_url, endpoint, details)


def _course_block_locator(course_id: str) -> str:
    """Return the usage key of the course's own block, the root the rest of a course hangs from."""
    return f"block-v1:{course_id.removeprefix('course-v1:')}+type@course+block@course"


async def _hide_course_from_learners(created: dict[str, Any], client: OpenEdxClient) -> bool:
    """Make a newly created course private, and report whether it is.

    Sections and subsections are published the moment they are created, so without this gate the
    outline of a course still being written is already visible to its learners. The staff lock hides
    the course's content; the course also leaves the catalog and its About page, and enrollment is
    closed to everyone but staff. All three come off when the author publishes the course.

    A failure is not raised: the course exists either way, and deciding it failed to be created
    would leave the author with a course they were never told about. The caller reports the
    state instead, so an author is never left assuming their draft is private.

    Runs on the caller's open ``client`` for the same reason the language write does: the call
    goes to the same host with the same token, so a second client would only mean a second
    connection pool.
    """
    course_id = created.get("id")
    if not course_id:
        logger.error("Cannot hide course from learners: created course has no id in %r", created)
        return False
    endpoint = _xblock_endpoint(str(course_id), _course_block_locator(str(course_id)))
    try:
        await client.patch(client.studio_url, endpoint, {"metadata": PRIVATE_COURSE_SETTINGS})
    except (LMSRequestError, AuthenticationError, ValueError, aiohttp.ClientError, TimeoutError) as err:
        logger.error("Course %s created but not hidden from learners: %s", course_id, err)
        return False
    return True
