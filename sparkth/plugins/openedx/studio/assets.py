"""Studio requests that upload course files, and the static paths the files are used by."""

import json
import re
import urllib.parse
from dataclasses import replace
from typing import Any

import aiohttp

from sparkth.lib.enums import Method
from sparkth.lib.exceptions import LMSRequestError
from sparkth.plugins.openedx.client import OpenEdxClient
from sparkth.plugins.openedx.exceptions import CourseFileNotUploaded
from sparkth.plugins.storyboard.lib.types import CourseFile

FILE_ASSETS_ENDPOINT = "api/contentstore/v0/file_assets/{course_id}"

# The only media types uploaded: Studio serves a file with the type it was sent under, so a type that
# can carry script, such as HTML or SVG, never goes through.
ALLOWED_MEDIA_TYPES = frozenset({"image/png", "image/jpeg", "image/gif", "image/webp"})

# Every form of a course's asset URL: Studio writes it with ``block@``, and reads it back with ``block/``,
# a version prefix holding the file's digest, and the host of a content delivery network in front.
_ASSET_URL_PATTERN = (
    r"(?:(?:https?:)?//[^/\s\"'<>]+)?"
    r"(?:/assets/courseware/v\d+/[0-9a-f]{32})?"
    r"/asset-v1:{run}\+type@asset\+block[@/]([^\s\"'<>]+)"
)


def _create_form(file: CourseFile) -> aiohttp.FormData:
    """Create the multipart form that carries ``file`` in the field Studio reads it from."""
    form = aiohttp.FormData()
    form.add_field("file", file.content, filename=file.file_name, content_type=file.mime_type)
    return form


def get_portable_data(data: str, course_id: str) -> str:
    """Return ``data`` with each asset URL of the course rewritten to its ``/static/`` path.

    The ``/static/`` path is the form that survives a copy of the course to another run. Asset URLs of
    another course, and everything else in ``data``, are left as they are. An asset URL is matched in
    each form Studio writes it in, whether it has a digest, a content delivery host or a quoted name.

    Args:
        data: Text, such as a block's HTML, that may hold asset URLs.
        course_id: The course whose asset URLs are rewritten, such as ``course-v1:Org+N+R``.

    Returns:
        ``data`` with each asset URL of the course replaced by its static path.
    """
    pattern = _ASSET_URL_PATTERN.replace("{run}", re.escape(course_id.removeprefix("course-v1:")))
    return re.sub(pattern, lambda match: "/static/" + urllib.parse.unquote(match[1]), data)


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
        CourseFileNotUploaded: When the file is not an image of a type Studio may serve.
        LMSRequestError: When Studio refuses the file, cannot be reached, or replies without a path.
    """
    media_type = file.mime_type.split(";")[0].strip().lower()
    if media_type not in ALLOWED_MEDIA_TYPES:
        raise CourseFileNotUploaded(
            f"{file.file_name} is not an image of a type that can be uploaded: {file.mime_type!r}"
        )
    file = replace(file, mime_type=media_type)
    endpoint = FILE_ASSETS_ENDPOINT.format(course_id=course_id)
    try:
        reply = await client.upload(client.studio_url, endpoint, lambda: _create_form(file))
    except LMSRequestError as err:
        raise LMSRequestError(err.method, err.url, err.status_code, _get_studio_reason(err.message)) from err
    path = _get_static_path(reply, course_id)
    if path is None:
        raise LMSRequestError(Method.POST, endpoint, 502, f"Studio's reply for {file.file_name} has no static path")
    return path


def _get_studio_reason(message: str) -> str:
    """Return the reason in a refusal's body, which Studio gives as ``error``, or the text as it is."""
    try:
        body = json.loads(message)
    except json.JSONDecodeError:
        return message
    reason = body.get("error") if isinstance(body, dict) else None
    return reason if isinstance(reason, str) else message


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
