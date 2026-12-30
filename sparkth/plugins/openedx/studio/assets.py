"""Studio requests that upload course files, and the static paths the files are used by."""

import re
from typing import Any

import aiohttp

from sparkth.lib.enums import Method
from sparkth.lib.exceptions import LMSRequestError
from sparkth.plugins.openedx.client import OpenEdxClient
from sparkth.plugins.storyboard.lib.types import CourseFile

FILE_ASSETS_ENDPOINT = "api/contentstore/v0/file_assets/{course_id}"


def _create_form(file: CourseFile) -> aiohttp.FormData:
    """Create the multipart form that carries ``file`` in the field Studio reads it from."""
    form = aiohttp.FormData()
    form.add_field("file", file.content, filename=file.file_name, content_type=file.mime_type)
    return form


def get_portable_data(data: str, course_id: str) -> str:
    """Return ``data`` with each asset URL of the course rewritten to its ``/static/`` path.

    The ``/static/`` path is the form that survives a copy of the course to another run. Asset URLs of
    another course, and everything else in ``data``, are left as they are.

    Args:
        data: Text, such as a block's HTML, that may hold asset URLs.
        course_id: The course whose asset URLs are rewritten, such as ``course-v1:Org+N+R``.

    Returns:
        ``data`` with each asset URL of the course replaced by its static path.
    """
    run = re.escape(course_id.removeprefix("course-v1:"))
    return re.sub(rf"/asset-v1:{run}\+type@asset\+block@([^\s\"'<>]+)", r"/static/\1", data)


async def upload_course_file(client: OpenEdxClient, course_id: str, file: CourseFile) -> str:
    """Upload ``file`` to the course's files in Studio and return its ``/static/`` path.

    Studio may rename a file it stores, so the path comes from Studio's reply, not from the file's name.

    Args:
        client: The client that sends the request to Studio.
        course_id: The course the file is uploaded to, such as ``course-v1:Org+N+R``.
        file: The file to upload.

    Returns:
        The ``/static/`` path the course's content refers to the file by.

    Raises:
        LMSRequestError: When Studio refuses the file, cannot be reached, or replies without a path.
    """
    endpoint = FILE_ASSETS_ENDPOINT.format(course_id=course_id)
    reply = await client.upload(client.studio_url, endpoint, lambda: _create_form(file))
    path = _get_static_path(reply, course_id)
    if path is None:
        raise LMSRequestError(Method.POST, endpoint, 502, f"Studio's reply for {file.file_name} has no static path")
    return path


def _get_static_path(reply: dict[str, Any], course_id: str) -> str | None:
    """Return the ``/static/`` path in an upload reply, or ``None`` when the reply holds none."""
    asset = reply.get("asset")
    if not isinstance(asset, dict):
        return None
    portable_url = asset.get("portable_url")
    if isinstance(portable_url, str) and portable_url.startswith("/static/"):
        return portable_url
    url = asset.get("url")
    if isinstance(url, str):
        path = get_portable_data(url, course_id)
        if path.startswith("/static/"):
            return path
    return None
