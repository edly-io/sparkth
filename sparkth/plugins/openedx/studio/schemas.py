"""Request and response bodies of the Studio routes.

This module was generated with LLM (Claude) assistance.
"""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from sparkth.plugins.compose.lib.studio import BLOCK_KEY_PATTERN, COURSE_KEY_PATTERN, SITE_ID_PATTERN, BlockChange
from sparkth.plugins.openedx.enums import UndoStatus

# The most blocks one request may ask to undo.
MAX_UNDO_LOCATORS = 200


class StudioSessionRequest(BaseModel):
    """What Studio sends to open a session for the signed-in author.

    Attributes:
        site_id: The id the Open edX site is registered under.
        course_key: The course the author is working in.
        token: The JWT Studio minted for the author.
    """

    model_config = ConfigDict(extra="forbid")

    site_id: str = Field(pattern=SITE_ID_PATTERN, max_length=64)
    course_key: str = Field(max_length=255, pattern=COURSE_KEY_PATTERN)
    token: str = Field(min_length=1, max_length=8192, repr=False)


class StudioSessionUser(BaseModel):
    """The Sparkth user a Studio session acts as."""

    id: int
    username: str
    name: str


class StudioSessionResponse(BaseModel):
    """An opened Studio session: the Sparkth token to send with later requests, and who it acts as."""

    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    user: StudioSessionUser
    site_id: str


class UndoChangesRequest(BaseModel):
    """What Studio sends to undo blocks a Compose reply created.

    Attributes:
        conversation_id: The conversation the reply belongs to.
        message_id: The id of the reply whose changes are undone.
        locators: The usage keys of the blocks to remove.
    """

    model_config = ConfigDict(extra="forbid")

    conversation_id: UUID
    message_id: int = Field(gt=0)
    locators: list[Annotated[str, Field(pattern=BLOCK_KEY_PATTERN, max_length=255)]] = Field(
        min_length=1, max_length=MAX_UNDO_LOCATORS
    )


class UndoResult(BaseModel):
    """What became of one block an author asked to undo.

    Attributes:
        locator: The block's usage key, as it was sent.
        status: Whether the block was removed, was gone already, is not one the reply created, or could not be removed.
        detail: A sentence for the author when the block was not removed; absent otherwise.
    """

    locator: str
    status: UndoStatus
    detail: str | None = None


class UndoChangesResponse(BaseModel):
    """The outcome of an undo: one result per block asked for, and the reply's change set as it is now stored.

    Attributes:
        results: One result per distinct block, in the order the blocks were asked for.
        change_set: Every change of the reply, each marked with whether it is undone.
    """

    results: list[UndoResult]
    change_set: list[BlockChange]
