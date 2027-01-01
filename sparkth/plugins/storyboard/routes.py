"""Routes of the storyboard plugin."""

from fastapi import APIRouter, Depends
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.auth import get_current_user_id
from sparkth.lib.db import get_async_session
from sparkth.lib.i18n import _
from sparkth.plugins.storyboard.change_sets import get_change_set_or_raise, get_storyboard_course_or_none
from sparkth.plugins.storyboard.models import StoryboardChangeSet, StoryboardCourse
from sparkth.plugins.storyboard.schemas import AttachStoryboardsRequest, AttachStoryboardsResponse, ChangeSetPreview
from sparkth.plugins.storyboard.service import attach_storyboard_links
from sparkth.plugins.storyboard.summary import (
    get_course_run_or_none,
    get_course_title_or_none,
    get_module_count,
    get_modules_written,
    get_questions,
    get_review_groups,
    get_unsettled_parts,
)
from sparkth.plugins.storyboard.tools import get_lms_name

router = APIRouter()


@router.post("/documents")
async def attach_storyboards(
    request: AttachStoryboardsRequest,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_async_session),
) -> AttachStoryboardsResponse:
    """Attach the storyboards that the pasted links point to, reporting an error per link.

    Args:
        request: The pasted links.
        user_id: The author the documents are attached for.
        session: The database session.

    Returns:
        The documents attached and the links that were not.
    """
    return await attach_storyboard_links(user_id, request.links, session)


def _create_change_set_preview(change_set: StoryboardChangeSet, course: StoryboardCourse | None) -> ChangeSetPreview:
    """Create the preview of a change set.

    Args:
        change_set: The change set.
        course: The storyboard course built from it, or None before it is applied.

    Returns:
        The preview, with the course key, its Studio address and the parts that are not settled once the course
        exists, and what the course card shows: the course, how many modules are written, the questions and the
        review-later flags.
    """
    return ChangeSetPreview.model_validate(
        {
            "id": change_set.id,
            "kind": change_set.kind,
            "status": change_set.status,
            "flags": change_set.flags,
            "destination_lms": _(get_lms_name(change_set.outline["writer"])),
            "course_key": None if course is None else course.course_key,
            "studio_url": None if course is None else course.url,
            "unsettled_parts": [] if course is None else get_unsettled_parts(change_set, course),
            "course_title": get_course_title_or_none(change_set),
            "course_run": get_course_run_or_none(change_set),
            "module_count": get_module_count(change_set),
            "modules_written": get_modules_written(change_set),
            "questions": get_questions(change_set),
            "review_groups": get_review_groups(change_set),
        }
    )


@router.get("/change-sets/{change_set_id}")
async def get_change_set(
    change_set_id: int,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_async_session),
) -> ChangeSetPreview:
    """Get what the course card shows for a change set.

    Args:
        change_set_id: The change set's id.
        user_id: The author the change set must belong to.
        session: The database session.

    Returns:
        The change set's course card fields, and its course key and unsettled parts once applied.
    """
    change_set = await get_change_set_or_raise(change_set_id, user_id, session)
    course_id = change_set.storyboard_course_id
    course = None if course_id is None else await get_storyboard_course_or_none(course_id, session)
    return _create_change_set_preview(change_set, course)
