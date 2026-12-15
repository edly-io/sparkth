"""Asks Studio whether an author may edit a course, using the author's own token.

This module was generated with LLM (Claude) assistance.
"""

import asyncio
from typing import Literal
from urllib.parse import quote

from aiohttp import ClientError
from pydantic import BaseModel, Field, ValidationError

from sparkth.lib.enums import Auth, Method
from sparkth.lib.exceptions import LMSRequestError
from sparkth.lib.http import BaseHttpClient
from sparkth.lib.i18n import _
from sparkth.lib.log import get_logger
from sparkth.plugins.openedx.constants import STUDIO_ACCESS_CHECK_TIMEOUT_SECONDS
from sparkth.plugins.openedx.exceptions import (
    ComposeDisabledForCourse,
    CourseAccessCheckFailed,
    CourseAccessDenied,
)
from sparkth.plugins.openedx.models import OpenEdxSite

logger = get_logger(__name__)

# The statuses Studio answers with when the author may not edit the course or the course is unknown.
_REFUSAL_STATUSES = (401, 403, 404)


class CourseComposeSettings(BaseModel):
    """What a course lets Compose do. A course that sends no settings allows everything.

    Attributes:
        enabled: Whether Compose is switched on in the course's own settings.
        allow_activities: Whether Compose may add activities other plugins build.
        allow_documents: Whether Compose may read documents the author attaches.
    """

    enabled: bool = True
    allow_activities: bool = True
    allow_documents: bool = True


class CourseAccess(BaseModel):
    """Studio's answer to whether an author may edit a course.

    Attributes:
        lms_user_id: The author's user id on the Open edX site.
        username: The author's username there.
        email: The author's email there.
        name: The author's full name there; may be empty.
        course_key: The course the answer is about.
        role: The author's role in the course.
        can_write: Whether the author may edit the course.
        enabled: Whether Compose is switched on for the course.
        settings: What the course lets Compose do.
    """

    lms_user_id: int
    username: str = Field(min_length=1, max_length=255)
    email: str = Field(pattern=r"^\S+@\S+$", max_length=254)
    name: str = ""
    course_key: str
    role: Literal["instructor", "staff", "global_staff"]
    can_write: bool
    enabled: bool
    settings: CourseComposeSettings = Field(default_factory=CourseComposeSettings)


class StudioAccessClient(BaseHttpClient):
    """HTTP client for Studio that sends one author's token with every request."""

    def __init__(self, studio_url: str, author_token: str) -> None:
        super().__init__(studio_url, Auth.JWT)
        self.author_token = author_token

    @property
    def token(self) -> str:
        """The author token the client was built with."""
        return self.author_token

    async def get_course_access(self, course_key: str) -> dict[str, object]:
        """Return Studio's raw answer to the access check for ``course_key``.

        Raises:
            LMSRequestError: Studio answers with an error status or a body that is not a JSON object.
        """
        endpoint = f"api/sparkth/v1/courses/{quote(course_key, safe=':+')}/access"
        result = await self._request(Method.GET, endpoint)
        if not isinstance(result, dict):
            raise LMSRequestError(Method.GET, endpoint, 200, "Expected a JSON object")
        return result


async def get_course_access(site: OpenEdxSite, course_key: str, author_token: str) -> CourseAccess:
    """Return Studio's answer to whether the bearer of ``author_token`` may edit ``course_key``.

    The answer must be about the course that was asked for.

    Raises:
        CourseAccessDenied: Studio refuses the author, or does not know the course.
        CourseAccessCheckFailed: Studio cannot be reached in time, or its answer cannot be used.
    """
    try:
        async with asyncio.timeout(STUDIO_ACCESS_CHECK_TIMEOUT_SECONDS):
            async with StudioAccessClient(site.studio_url, author_token) as client:
                answer = await client.get_course_access(course_key)
        access = CourseAccess.model_validate(answer)
    except LMSRequestError as e:
        if e.status_code in _REFUSAL_STATUSES:
            raise CourseAccessDenied(_("You need edit access to this course")) from None
        logger.error(f"Open edX site '{site.id}' answered the course access check with status {e.status_code}")
        raise CourseAccessCheckFailed(_("Studio could not confirm your access to this course")) from None
    except (ClientError, TimeoutError) as e:
        logger.error(f"Could not reach Open edX site '{site.id}' for a course access check: {type(e).__name__}")
        raise CourseAccessCheckFailed(_("Studio could not confirm your access to this course")) from None
    except ValidationError as e:
        # Log only where each field failed; the error's input holds the author's details.
        problems = [(".".join(map(str, error["loc"])), error["type"]) for error in e.errors()]
        logger.error(f"Open edX site '{site.id}' answered the course access check in an unexpected shape: {problems}")
        raise CourseAccessCheckFailed(_("Studio could not confirm your access to this course")) from None

    if access.course_key != course_key:
        logger.error(f"Open edX site '{site.id}' answered the course access check for another course")
        raise CourseAccessCheckFailed(_("Studio could not confirm your access to this course"))
    return access


def ensure_compose_allowed(access: CourseAccess) -> None:
    """Refuse an access answer that does not let its author use Compose in the course.

    Args:
        access: Studio's answer for the author and the course.

    Raises:
        CourseAccessDenied: The author may not edit the course.
        ComposeDisabledForCourse: Compose is switched off for the course.
    """
    if not access.can_write:
        raise CourseAccessDenied(_("You need edit access to this course"))
    if not access.enabled or not access.settings.enabled:
        raise ComposeDisabledForCourse(_("Compose is switched off for this course"))
