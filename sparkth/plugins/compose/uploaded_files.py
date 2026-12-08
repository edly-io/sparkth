"""The files uploaded from the computer in a conversation, kept in the cache between turns.

A file's text arrives once, with the turn it is attached to. The cache holds it for the turns after
that, so it never enters the database, and forgets it when the conversation goes quiet.
"""

from uuid import UUID

from sparkth.lib.cache import CacheService, get_cache_service
from sparkth.lib.i18n import _
from sparkth.lib.settings import get_settings
from sparkth.plugins.compose.constants import (
    COMPOSE_PLUGIN_NAME,
    MAX_COMBINED_UPLOAD_BYTES,
    UPLOADED_FILES_TTL_SECONDS,
)
from sparkth.plugins.compose.context.files import FileContext
from sparkth.plugins.compose.exceptions import UploadedFilesTooLarge
from sparkth.plugins.compose.schemas import UploadedFile


def _get_cache() -> CacheService:
    settings = get_settings()
    return get_cache_service(settings.REDIS_URL, settings.REDIS_KEY_TTL)


def _get_cache_key(conversation_uuid: UUID) -> str:
    return _get_cache().make_key(COMPOSE_PLUGIN_NAME, "files", str(conversation_uuid))


async def get_uploaded_files(conversation_uuid: UUID) -> list[UploadedFile]:
    """Return the conversation's uploaded files, oldest first.

    There are none once they have expired, or when the cache can't be reached.
    """
    cached_files = await _get_cache().get_json(_get_cache_key(conversation_uuid)) or []
    return [UploadedFile.model_validate(file) for file in cached_files]


async def update_file_context(conversation_uuid: UUID, new_files: list[UploadedFile]) -> FileContext:
    """Add new files to the conversation's existing files, cut them all to the files' token cap, and keep them.

    A new file replaces an existing one of the same name, so a retried turn or an edited file is
    never kept twice. Every call keeps the files for another full period, so they last as long as
    the conversation is in use. When the cache can't be reached, the new files are returned but not
    kept.

    Args:
        conversation_uuid: The conversation the files belong to.
        new_files: The files that came with the turn.

    Returns:
        The conversation's files as they are kept, oldest first, with a record of each file not used in full:
        a file that crossed the cap has lost its end, and the files after it are dropped.

    Raises:
        UploadedFilesTooLarge: The new files would take the conversation's files over the size limit.
            Nothing is kept.
    """
    existing_files = await get_uploaded_files(conversation_uuid)
    new_names = {file.name for file in new_files}
    files = [file for file in existing_files if file.name not in new_names] + new_files
    if new_files and sum(file.size for file in files) > MAX_COMBINED_UPLOAD_BYTES:
        raise UploadedFilesTooLarge(
            _("These files weren't attached. A conversation can hold up to {limit_kb} KB of attachments.").format(
                limit_kb=MAX_COMBINED_UPLOAD_BYTES // 1024
            )
        )
    file_context = FileContext(files)
    file_context.prune()
    if file_context.files:
        await _get_cache().set_json(
            _get_cache_key(conversation_uuid),
            [file.model_dump() for file in file_context.files],
            UPLOADED_FILES_TTL_SECONDS,
        )
    return file_context


async def remove_uploaded_file(conversation_uuid: UUID, file_name: str) -> None:
    """Remove the file called ``file_name`` from the conversation's uploaded files.

    Nothing happens when the conversation has no file of that name.
    """
    cache, key = _get_cache(), _get_cache_key(conversation_uuid)
    remaining_files = [file for file in await get_uploaded_files(conversation_uuid) if file.name != file_name]
    if remaining_files:
        await cache.set_json(key, [file.model_dump() for file in remaining_files], UPLOADED_FILES_TTL_SECONDS)
    else:
        await cache.delete(key)
