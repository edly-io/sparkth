from collections.abc import Iterator
from typing import cast

import pytest
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.auth import bind_current_user_id
from sparkth.lib.rag import bind_readable_document_ids
from sparkth.lib.testing import make_user, restrict_plugin_use
from sparkth.plugins.storyboard.constants import STORYBOARD_PLUGIN_NAME
from sparkth.plugins.storyboard.exceptions import StoryboardNotAttached, StoryboardReaderUnavailable
from sparkth.plugins.storyboard.lib.hooks import StoryboardReader
from sparkth.plugins.storyboard.lib.types import Storyboard
from sparkth.plugins.storyboard.reading import get_attached_storyboard_ids, get_attached_storyboards
from sparkth.plugins.storyboard.tests.helpers import create_attached_document, create_stub_reader, register_stub_reader

pytestmark = pytest.mark.usefixtures("default_user_roles")

READER_NAME = "stub-reading-docs"
READER_PLUGIN_NAME = "stub-reading-owner"


class ReadRecorder:
    """Records each storyboard a stub reader is asked for.

    Attributes:
        calls: The external id and the document id of each read, in call order.
    """

    def __init__(self) -> None:
        self.calls: list[tuple[str, int]] = []

    async def get_storyboard(self, external_id: str, document_id: int) -> Storyboard:
        """Get an empty storyboard titled after the external id, and record the call."""
        self.calls.append((external_id, document_id))
        return Storyboard(document_id, f"Title of {external_id}", "rev-1", ())


@pytest.fixture
def recorder() -> ReadRecorder:
    """Create the recorder of the stub reader's reads."""
    return ReadRecorder()


@pytest.fixture
def stub_reader(recorder: ReadRecorder) -> Iterator[StoryboardReader]:
    """Register a reader that records its reads for the test, and let its plugin go afterwards."""
    with register_stub_reader(
        READER_PLUGIN_NAME, create_stub_reader(READER_NAME, get_storyboard=recorder.get_storyboard)
    ) as reader:
        yield reader


@pytest.mark.usefixtures("stub_reader")
async def test_attached_storyboards_are_read_through_their_reader_in_order(
    session: AsyncSession, recorder: ReadRecorder, stub_reader: StoryboardReader
) -> None:
    """Each document is read by the reader of its row, in the order the ids were given."""
    user_id = cast(int, (await make_user(session, "author")).id)
    first = await create_attached_document(session, user_id, "doc-a", READER_NAME)
    second = await create_attached_document(session, user_id, "doc-b", READER_NAME)
    bind_current_user_id(user_id)

    read = await get_attached_storyboards([second, first], session)

    assert [item.storyboard.document_id for item in read] == [second, first]
    assert [item.storyboard.title for item in read] == ["Title of doc-b", "Title of doc-a"]
    assert [item.reader for item in read] == [stub_reader, stub_reader]
    assert recorder.calls == [("doc-b", second), ("doc-a", first)]


@pytest.mark.usefixtures("stub_reader")
async def test_a_document_not_attached_to_the_chat_is_refused(session: AsyncSession) -> None:
    """A document outside the chat's readable set reads as missing, and reads once it is in the set."""
    user_id = cast(int, (await make_user(session, "author")).id)
    attached = await create_attached_document(session, user_id, "doc-a", READER_NAME)
    other = await create_attached_document(session, user_id, "doc-b", READER_NAME)
    bind_current_user_id(user_id)
    bind_readable_document_ids([attached])

    assert len(await get_attached_storyboards([attached], session)) == 1  # positive control
    with pytest.raises(StoryboardNotAttached) as raised:
        await get_attached_storyboards([attached, other], session)

    assert raised.value.document_id == other


@pytest.mark.usefixtures("stub_reader")
@pytest.mark.parametrize(("source", "reader"), [("rag", READER_NAME), (STORYBOARD_PLUGIN_NAME, None)])
async def test_a_document_that_is_not_a_storyboard_is_refused(
    session: AsyncSession, source: str, reader: str | None
) -> None:
    """A document of another source, or one with no storyboard row, is refused; a storyboard one is read."""
    user_id = cast(int, (await make_user(session, "author")).id)
    storyboard = await create_attached_document(session, user_id, "doc-a", READER_NAME)
    refused = await create_attached_document(session, user_id, "doc-b", reader, source)
    bind_current_user_id(user_id)

    assert len(await get_attached_storyboards([storyboard], session)) == 1  # positive control
    with pytest.raises(StoryboardNotAttached) as raised:
        await get_attached_storyboards([refused], session)

    assert raised.value.document_id == refused


@pytest.mark.usefixtures("stub_reader")
async def test_a_storyboard_of_a_reader_the_author_cannot_use_is_refused(
    session: AsyncSession, recorder: ReadRecorder
) -> None:
    """A reader whose plugin the author may not use is unavailable, and is not called."""
    user_id = cast(int, (await make_user(session, "author")).id)
    assert user_id == 1  # restrict_plugin_use acts on user 1
    document_id = await create_attached_document(session, user_id, "doc-a", READER_NAME)
    bind_current_user_id(user_id)
    assert len(await get_attached_storyboards([document_id], session)) == 1  # positive control
    recorder.calls.clear()

    await restrict_plugin_use(session, STORYBOARD_PLUGIN_NAME)
    with pytest.raises(StoryboardReaderUnavailable) as raised:
        await get_attached_storyboards([document_id], session)

    assert raised.value.reader_name == READER_NAME
    assert recorder.calls == []


@pytest.mark.usefixtures("stub_reader")
async def test_a_second_user_never_reads_another_users_storyboards(session: AsyncSession) -> None:
    """Another author's storyboard document reads as missing, even when the chat names its id."""
    owner_id = cast(int, (await make_user(session, "owner")).id)
    other_id = cast(int, (await make_user(session, "other")).id)
    document_id = await create_attached_document(session, owner_id, "doc-a", READER_NAME)
    bind_readable_document_ids([document_id])

    bind_current_user_id(owner_id)
    assert len(await get_attached_storyboards([document_id], session)) == 1  # positive control: the owner reads it
    bind_current_user_id(other_id)
    with pytest.raises(StoryboardNotAttached) as raised:
        await get_attached_storyboards([document_id], session)

    assert raised.value.document_id == document_id


@pytest.mark.usefixtures("stub_reader")
async def test_the_attached_storyboard_ids_are_the_readable_storyboards_of_the_author(session: AsyncSession) -> None:
    """Only readable documents that are storyboards with a row count, in id order; unbound, none are named."""
    user_id = cast(int, (await make_user(session, "author")).id)
    other_id = cast(int, (await make_user(session, "other")).id)
    second = await create_attached_document(session, user_id, "doc-b", READER_NAME)
    first = await create_attached_document(session, user_id, "doc-a", READER_NAME)
    not_a_storyboard = await create_attached_document(session, user_id, "doc-c", READER_NAME, "rag")
    no_row = await create_attached_document(session, user_id, "doc-d", None)
    foreign = await create_attached_document(session, other_id, "doc-e", READER_NAME)
    outside = await create_attached_document(session, user_id, "doc-f", READER_NAME)
    bind_current_user_id(user_id)

    assert await get_attached_storyboard_ids(session) == []  # unbound: nothing is attached to a chat
    bind_readable_document_ids([second, first, not_a_storyboard, no_row, foreign])

    assert await get_attached_storyboard_ids(session) == sorted([first, second])
    assert outside not in await get_attached_storyboard_ids(session)
