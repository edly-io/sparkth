"""The files uploaded from the computer in a conversation, kept in the cache between turns.

A file's text arrives once, with the turn it is attached to. The cache holds it for the turns after
that, so it never enters the database, and forgets it when the conversation goes quiet.
"""

from uuid import UUID

import tiktoken

from sparkth.lib.cache import CacheService, get_cache_service
from sparkth.lib.i18n import _
from sparkth.lib.settings import get_settings
from sparkth.plugins.compose.constants import (
    COMPOSE_PLUGIN_NAME,
    MAX_COMBINED_UPLOAD_BYTES,
    MAX_COMBINED_UPLOAD_TOKENS,
    UPLOADED_FILES_TTL_SECONDS,
)
from sparkth.plugins.compose.exceptions import UploadedFilesTooLarge
from sparkth.plugins.compose.schemas import UploadedFile


def _get_cache() -> CacheService:
    settings = get_settings()
    return get_cache_service(settings.REDIS_URL, settings.REDIS_KEY_TTL)


def _get_cache_key(conversation_uuid: UUID) -> str:
    return _get_cache().make_key(COMPOSE_PLUGIN_NAME, "files", str(conversation_uuid))


class _CachedUploadedFile(UploadedFile):
    original_size: int | None = None

    def upload_size(self) -> int:
        return self.original_size if self.original_size is not None else len(self.text.encode("utf-8"))


async def _get_cached_files(conversation_uuid: UUID) -> list[_CachedUploadedFile]:
    cached_files = await _get_cache().get_json(_get_cache_key(conversation_uuid)) or []
    return [_CachedUploadedFile.model_validate(file) for file in cached_files]


async def get_uploaded_files(conversation_uuid: UUID) -> list[UploadedFile]:
    """Return the conversation's uploaded files, oldest first.

    There are none once they have expired, or when the cache can't be reached.
    """
    return [UploadedFile(name=file.name, text=file.text) for file in await _get_cached_files(conversation_uuid)]


async def add_uploaded_files(conversation_uuid: UUID, new_files: list[UploadedFile]) -> list[UploadedFile]:
    """Add ``new_files`` to the conversation's existing files and return them all, oldest first.

    A new file replaces an existing one of the same name, so a retried turn or an edited file is
    never kept twice. Every call keeps the files for another full period, so they last as long as
    the conversation is in use. When the cache can't be reached, the new files are returned but not
    kept.

    Raises:
        UploadedFilesTooLarge: ``new_files`` would take the conversation's files' text over the limit. Nothing
            is kept.
    """
    files, _ = await add_uploaded_files_with_notices(conversation_uuid, new_files)
    return files


async def add_uploaded_files_with_notices(
    conversation_uuid: UUID, new_files: list[UploadedFile]
) -> tuple[list[UploadedFile], list[str]]:
    """Store new files and return the files plus durable notices for token-truncated inputs."""
    existing_files = await _get_cached_files(conversation_uuid)
    if not new_files:
        if existing_files:
            await _get_cache().set_json(
                _get_cache_key(conversation_uuid),
                [file.model_dump() for file in existing_files],
                UPLOADED_FILES_TTL_SECONDS,
            )
        return [UploadedFile(name=file.name, text=file.text) for file in existing_files], []
    new_names = {file.name for file in new_files}
    retained = [file for file in existing_files if file.name not in new_names]
    total_bytes = sum(file.upload_size() for file in retained) + sum(
        len(file.text.encode("utf-8")) for file in new_files
    )
    if total_bytes > MAX_COMBINED_UPLOAD_BYTES:
        raise UploadedFilesTooLarge(_("The files in this conversation can total at most 100 KB."))
    encoding = tiktoken.get_encoding("cl100k_base")
    used = sum(len(encoding.encode_ordinary(file.text)) for file in existing_files if file.name not in new_names)
    notices: list[str] = []
    adjusted: list[_CachedUploadedFile] = []
    for file in new_files:
        original_size = len(file.text.encode("utf-8"))
        tokens = encoding.encode_ordinary(file.text)
        remaining = max(0, MAX_COMBINED_UPLOAD_TOKENS - used)
        if len(tokens) > remaining:
            kept = encoding.decode_bytes(tokens[:remaining]).decode("utf-8", errors="ignore")
            kept_tokens = len(encoding.encode_ordinary(kept))
            while kept_tokens > remaining:
                kept = kept[:-1]
                kept_tokens = len(encoding.encode_ordinary(kept))
            notices.append(f"{file.name}: {kept_tokens:,} tokens used; the end was left out.")
            file = UploadedFile(name=file.name, text=kept)
        used += len(encoding.encode_ordinary(file.text))
        adjusted.append(_CachedUploadedFile(name=file.name, text=file.text, original_size=original_size))
    files = retained + adjusted
    if files:
        await _get_cache().set_json(
            _get_cache_key(conversation_uuid), [file.model_dump() for file in files], UPLOADED_FILES_TTL_SECONDS
        )
    return [UploadedFile(name=file.name, text=file.text) for file in files], notices


async def remove_uploaded_file(conversation_uuid: UUID, file_name: str) -> None:
    """Remove the file called ``file_name`` from the conversation's uploaded files.

    Nothing happens when the conversation has no file of that name.
    """
    cache, key = _get_cache(), _get_cache_key(conversation_uuid)
    remaining_files = [file for file in await _get_cached_files(conversation_uuid) if file.name != file_name]
    if remaining_files:
        await cache.set_json(key, [file.model_dump() for file in remaining_files], UPLOADED_FILES_TTL_SECONDS)
    else:
        await cache.delete(key)
