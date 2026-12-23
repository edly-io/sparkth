"""The shapes Open edX Studio and Compose exchange when Compose runs inside Studio.

This module was generated with LLM (Claude) assistance.

No route accepts or sends these types.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from sparkth.plugins.compose.enums import ChangeAction, StudioSurface


class StudioTurnContext(BaseModel):
    """Where in an Open edX course the author is when they send a turn.

    Attributes:
        site_id: The id the Open edX site is registered under.
        course_key: The course the author is working in.
        surface: The Studio page the turn is sent from.
        block_key: The block that page shows, such as the open unit; absent on a page that shows none.
        selected_block_keys: The blocks the author selected on that page.
    """

    model_config = ConfigDict(extra="forbid")

    site_id: str = Field(min_length=1, max_length=64)
    course_key: str = Field(min_length=1, max_length=255)
    surface: StudioSurface
    block_key: str | None = Field(default=None, max_length=255)
    selected_block_keys: list[str] = Field(default_factory=list, max_length=100)


class BlockChange(BaseModel):
    """One block a turn created, updated or deleted in a course's draft.

    Attributes:
        action: What happened to the block.
        locator: The block's usage key.
        block_type: The block's type, such as ``vertical`` or ``html``.
        display_name: The block's title as the author sees it.
        parent_locator: The usage key of the block's parent; absent when it is not known.
        course_key: The course the block belongs to.
    """

    action: ChangeAction
    locator: str
    block_type: str
    display_name: str
    parent_locator: str | None = None
    course_key: str


class ChangeSetEvent(BaseModel):
    """The last status event of a streamed turn that wrote to a course: every block it changed."""

    done: Literal[False] = False
    status: Literal["change_set"] = "change_set"
    changes: list[BlockChange]
