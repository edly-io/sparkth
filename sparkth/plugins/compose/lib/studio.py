"""What Compose shares with the plugin that runs it inside Open edX Studio.

This module was generated with LLM (Claude) assistance.

A turn sent from Studio carries a ``StudioTurnContext``: where in a course the author is. While
that turn runs, a ``StudioTurn`` is bound for the tools it calls. They read the course in scope
from it and append every block they change to it.

The plugin that opens Studio sessions tells Compose about the request in progress through
``STUDIO_SESSION_PROVIDERS``. It registers one provider from its ``__init__``::

    STUDIO_SESSION_PROVIDERS.add_item(self, StudioSessionProvider(get_site_id, authorize_turn))
"""

from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.hooks import PluginHook
from sparkth.plugins.compose.lib.enums import ChangeAction, StudioSurface

# The id an Open edX site is registered under: a lower-case slug.
SITE_ID_PATTERN = r"^[a-z0-9]+(-[a-z0-9]+)*$"

# A course key in its string form, such as "course-v1:Org+Num+Run".
COURSE_KEY_PATTERN = r"^course-v1:[^/+\s]+\+[^/+\s]+\+[^/+\s]+$"

# A block's usage key, such as "block-v1:Org+Num+Run+type@vertical+block@abc".
BLOCK_KEY_PATTERN = r"^block-v1:[^/+\s]+\+[^/+\s]+\+[^/+\s]+\+type@[^/+@\s]+\+block@[^/+@\s]+$"


def is_block_in_course(block_key: str, course_key: str) -> bool:
    """Say whether a block's usage key belongs to a course.

    Args:
        block_key: The block's usage key.
        course_key: The course key, in its ``course-v1:`` form.

    Returns:
        Whether the usage key names a block of that course.
    """
    return block_key.startswith(f"block-v1:{course_key.removeprefix('course-v1:')}+type@")


def get_block_type(block_key: str) -> str:
    """Return the block type a usage key names, such as ``vertical`` or ``html``.

    Args:
        block_key: The block's usage key.

    Returns:
        The type, or an empty string when the key names none.
    """
    return block_key.partition("+type@")[2].partition("+block@")[0]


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

    site_id: str = Field(pattern=SITE_ID_PATTERN, max_length=64)
    course_key: str = Field(pattern=COURSE_KEY_PATTERN, max_length=255)
    surface: StudioSurface
    block_key: str | None = Field(default=None, pattern=BLOCK_KEY_PATTERN, max_length=255)
    selected_block_keys: list[str] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def validate_blocks_belong_to_the_course(self) -> Self:
        """Accept only blocks of the course the context names.

        Raises:
            ValueError: The open block or a selected block is not a usage key of the course.
        """
        if self.block_key is not None and not is_block_in_course(self.block_key, self.course_key):
            raise ValueError("block_key must be a block of course_key")
        for block_key in self.selected_block_keys:
            if len(block_key) > 255 or not is_block_in_course(block_key, self.course_key):
                raise ValueError("selected_block_keys must be blocks of course_key")
        return self


class BlockChange(BaseModel):
    """One block a turn created, updated or deleted in a course's draft.

    Attributes:
        action: What happened to the block.
        locator: The block's usage key.
        block_type: The block's type, such as ``vertical`` or ``html``.
        display_name: The block's title as the author sees it.
        parent_locator: The usage key of the block's parent; absent when it is not known.
        course_key: The course the block belongs to.
        undone: Whether the change was undone after the turn, so the block is as it was before.
        changed_fields: The fields an update changed, such as ``data`` or ``display_name``; absent
            for a block the turn created.
    """

    action: ChangeAction
    locator: str
    block_type: str
    display_name: str
    parent_locator: str | None = None
    course_key: str
    undone: bool = False
    changed_fields: list[str] | None = None


@dataclass
class StudioTurn:
    """A turn sent from Studio while it runs: where the author is, and what the turn changed so far.

    Attributes:
        context: Where in the course the author is. The turn may work in this course only.
        changes: Every block the turn's tools changed, in the order they changed them.
        snapshots: What the tools keep about each changed block for themselves, by usage key, such
            as the block as it was before. It is stored with the turn's reply and never sent.
    """

    context: StudioTurnContext
    changes: list[BlockChange] = field(default_factory=list)
    snapshots: dict[str, dict[str, Any]] = field(default_factory=dict)

    def get_created_locators(self) -> set[str]:
        """Get the usage keys of the blocks this turn created.

        Returns:
            The usage keys, empty when the turn created nothing.
        """
        return {change.locator for change in self.changes if change.action == ChangeAction.CREATED}


# The Studio turn in progress. One object per turn, so a tool running on another task appends to
# the list the turn's own task reads.
_studio_turn: ContextVar[StudioTurn | None] = ContextVar("compose_studio_turn", default=None)


def bind_studio_turn(turn: StudioTurn) -> None:
    """Bind ``turn`` as the Studio turn in progress for the rest of this context.

    Tasks started from this context share the same object.

    Args:
        turn: The turn that is about to run.
    """
    _studio_turn.set(turn)


def get_studio_turn_or_none() -> StudioTurn | None:
    """Get the Studio turn in progress.

    Returns:
        The turn, or ``None`` when the running turn was not sent from a Studio page.
    """
    return _studio_turn.get()


@dataclass(frozen=True)
class SiteAIKey:
    """The AI key a site pays for its authors' turns with.

    Attributes:
        config_id: The id of the stored AI key.
        owner_id: The id of the account that owns the key.
    """

    config_id: int
    owner_id: int


@dataclass(frozen=True)
class StudioTurnGrant:
    """What a Studio session lets one turn use.

    Attributes:
        site_id: The id of the site the session belongs to.
        ai_key: The site's AI key, or ``None`` when the site has none set up.
        allows_documents: Whether the turn may attach documents and files.
    """

    site_id: str
    ai_key: SiteAIKey | None
    allows_documents: bool


@dataclass(frozen=True)
class StudioSessionProvider:
    """How a plugin that opens Studio sessions answers Compose about the request in progress.

    Attributes:
        get_site_id: Returns the id of the site whose Studio session the request belongs to, or
            ``None`` when the request is not a Studio session.
        authorize_turn: Checks a turn of a Studio session and returns what the session grants it.
            It takes the session's site id, the turn's context or ``None``, the id of the user
            sending the turn and a database session, and raises when the turn may not run.
    """

    get_site_id: Callable[[], str | None]
    authorize_turn: Callable[[str, StudioTurnContext | None, int, AsyncSession], Awaitable[StudioTurnGrant]]


# One provider per plugin, read by Compose on every turn and conversation listing.
STUDIO_SESSION_PROVIDERS: PluginHook[StudioSessionProvider] = PluginHook()
