from typing import cast

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.documents import create_document
from sparkth.lib.testing import make_user
from sparkth.plugins.storyboard.constants import STORYBOARD_PLUGIN_NAME
from sparkth.plugins.storyboard.models import StoryboardDocument

pytestmark = pytest.mark.usefixtures("default_user_roles")


async def test_one_storyboard_row_per_author_and_doc(session: AsyncSession) -> None:
    """A second row for the same author, reader and external id is refused, but another author's is not."""
    author_id = cast(int, (await make_user(session, "author")).id)
    other_id = cast(int, (await make_user(session, "other")).id)
    first = await create_document(session, author_id, "A", None, STORYBOARD_PLUGIN_NAME)
    second = await create_document(session, author_id, "A again", None, STORYBOARD_PLUGIN_NAME)
    third = await create_document(session, other_id, "A", None, STORYBOARD_PLUGIN_NAME)
    session.add(
        StoryboardDocument(user_id=author_id, document_id=cast(int, first.id), reader="stub", external_id="abc")
    )
    session.add(StoryboardDocument(user_id=other_id, document_id=cast(int, third.id), reader="stub", external_id="abc"))
    await session.flush()  # positive control: the same doc for another author is accepted

    session.add(
        StoryboardDocument(user_id=author_id, document_id=cast(int, second.id), reader="stub", external_id="abc")
    )
    with pytest.raises(IntegrityError):
        await session.flush()
