from collections.abc import Iterator
from typing import cast

import pytest
from httpx import AsyncClient
from sqlalchemy.exc import IntegrityError
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.models.plugin import UserPluginPreference
from sparkth.lib.documents import Document, DocumentStatus, create_document, soft_delete_document
from sparkth.lib.models import User
from sparkth.lib.permissions import PLUGIN_USE
from sparkth.lib.testing import create_plugin, grant_global_permission, login_as, make_user, restrict_plugin_use
from sparkth.plugins.storyboard.constants import STORYBOARD_PLUGIN_NAME
from sparkth.plugins.storyboard.lib.exceptions import (
    StoryboardFormatNotSupported,
    StoryboardNotReadable,
    StoryboardSourceNotConnected,
)
from sparkth.plugins.storyboard.models import StoryboardDocument
from sparkth.plugins.storyboard.tests.helpers import create_stub_reader, register_stub_reader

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


STUB_READER_NAME = "stub-attach-docs"
STUB_READER_LABEL = "Stub Docs"
STUB_PLUGIN_NAME = "stub-attach-owner"
STUB_TITLES = {"a": "Storyboard A", "b": "Storyboard B"}
LINK_A = "https://stub.example/doc/a"
LINK_B = "https://stub.example/doc/b"
LINK_LOCKED = "https://stub.example/doc/locked"
LINK_OFFLINE = "https://stub.example/doc/offline"
LINK_WORD = "https://stub.example/doc/word"
LINK_SHAREPOINT = "https://contoso.sharepoint.example/doc/a"
ATTACH_URL = "/api/v1/storyboard/documents"


def get_stub_external_id(link: str) -> str | None:
    prefix = "https://stub.example/doc/"
    return link.removeprefix(prefix) if link.startswith(prefix) else None


async def get_stub_title(external_id: str) -> str:
    if external_id == "offline":
        raise StoryboardSourceNotConnected(STUB_READER_NAME)
    if external_id == "word":
        raise StoryboardFormatNotSupported(external_id)
    if external_id not in STUB_TITLES:
        raise StoryboardNotReadable(external_id)
    return STUB_TITLES[external_id]


@pytest.fixture
def stub_reader() -> Iterator[None]:
    """Register a reader of the stub source for the test, and let its plugin go afterwards."""
    reader = create_stub_reader(STUB_READER_NAME, STUB_READER_LABEL, get_stub_external_id, get_stub_title)
    with register_stub_reader(STUB_PLUGIN_NAME, reader):
        yield


@pytest.fixture
async def author(session: AsyncSession, current_user: User) -> User:
    """Create and commit the author row that the logged-in user stands for."""
    author = await make_user(session, "author")
    assert author.id == current_user.id  # the roles fixture and the logged-in user are user 1
    await session.commit()
    return author


async def get_documents(session: AsyncSession) -> list[Document]:
    return list((await session.exec(select(Document).order_by(col(Document.id)))).all())


async def get_storyboard_rows(session: AsyncSession) -> list[StoryboardDocument]:
    return list((await session.exec(select(StoryboardDocument))).all())


@pytest.mark.usefixtures("stub_reader", "author")
async def test_pasting_links_attaches_one_ready_storyboard_document_per_doc(
    client: AsyncClient, session: AsyncSession
) -> None:
    response = await client.post(ATTACH_URL, json={"links": [LINK_A, LINK_B]})

    assert response.status_code == 200
    body = response.json()
    assert [d["source"] for d in body["documents"]] == ["storyboard", "storyboard"]
    assert [d["name"] for d in body["documents"]] == ["Storyboard A", "Storyboard B"]
    assert body["errors"] == []
    documents = await get_documents(session)
    assert [(d.source, d.status, d.name) for d in documents] == [
        ("storyboard", DocumentStatus.READY, "Storyboard A"),
        ("storyboard", DocumentStatus.READY, "Storyboard B"),
    ]
    assert [d.id for d in documents] == [d["id"] for d in body["documents"]]


@pytest.mark.usefixtures("stub_reader", "author")
async def test_the_same_doc_pasted_again_reuses_its_document(client: AsyncClient, session: AsyncSession) -> None:
    first = (await client.post(ATTACH_URL, json={"links": [LINK_A]})).json()
    assert len(first["documents"]) == 1  # positive control: the first paste attaches it

    second = (await client.post(ATTACH_URL, json={"links": [f" {LINK_A} ", LINK_A]})).json()

    assert [d["id"] for d in second["documents"]] == [d["id"] for d in first["documents"]]
    assert len(await get_documents(session)) == 1
    assert len(await get_storyboard_rows(session)) == 1


@pytest.mark.usefixtures("stub_reader", "author")
async def test_pasting_a_doc_again_renames_its_document_to_the_current_title(
    client: AsyncClient, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = (await client.post(ATTACH_URL, json={"links": [LINK_A]})).json()["documents"][0]
    monkeypatch.setitem(STUB_TITLES, "a", "Renamed")

    second = (await client.post(ATTACH_URL, json={"links": [LINK_A]})).json()["documents"][0]

    assert (second["id"], second["name"]) == (first["id"], "Renamed")
    assert [(d.id, d.name) for d in await get_documents(session)] == [(first["id"], "Renamed")]


@pytest.mark.usefixtures("stub_reader")
async def test_a_second_author_gets_their_own_document_for_the_same_doc(
    client: AsyncClient, session: AsyncSession, author: User
) -> None:
    first = (await client.post(ATTACH_URL, json={"links": [LINK_A]})).json()
    other = await make_user(session, "other")
    await grant_global_permission(session, cast(int, other.id), PLUGIN_USE.name)
    login_as(client, other)

    second = (await client.post(ATTACH_URL, json={"links": [LINK_A]})).json()

    assert second["documents"][0]["id"] != first["documents"][0]["id"]
    assert sorted(row.user_id for row in await get_storyboard_rows(session)) == sorted(
        [cast(int, author.id), cast(int, other.id)]
    )


@pytest.mark.usefixtures("stub_reader", "author")
async def test_each_link_reports_its_own_error_without_failing_the_others(client: AsyncClient) -> None:
    other = "https://other.example/x"

    response = await client.post(ATTACH_URL, json={"links": [LINK_A, other, LINK_LOCKED, LINK_WORD, LINK_OFFLINE]})

    body = response.json()
    assert [d["name"] for d in body["documents"]] == ["Storyboard A"]
    assert [(e["link"], e["error"], e["source"]) for e in body["errors"]] == [
        (other, "not_recognised", None),
        (LINK_LOCKED, "not_readable", STUB_READER_LABEL),
        (LINK_WORD, "format_not_supported", STUB_READER_LABEL),
        (LINK_OFFLINE, "source_not_connected", STUB_READER_LABEL),
    ]


@pytest.mark.usefixtures("stub_reader", "author")
async def test_a_link_no_reader_recognises_names_the_readers_the_author_can_use(client: AsyncClient) -> None:
    response = await client.post(ATTACH_URL, json={"links": [LINK_SHAREPOINT]})

    [error] = response.json()["errors"]
    assert (error["link"], error["error"]) == (LINK_SHAREPOINT, "not_recognised")
    assert STUB_READER_LABEL in error["readers"]


@pytest.mark.usefixtures("stub_reader")
async def test_a_reader_the_author_switched_off_is_not_named(
    client: AsyncClient, session: AsyncSession, author: User
) -> None:
    row = await create_plugin(session, STUB_PLUGIN_NAME)
    readers_named = (await client.post(ATTACH_URL, json={"links": [LINK_SHAREPOINT]})).json()["errors"][0]["readers"]
    assert STUB_READER_LABEL in readers_named  # positive control: named until the preference is added
    session.add(UserPluginPreference(user_id=cast(int, author.id), plugin_id=cast(int, row.id), enabled=False))
    await session.commit()

    response = await client.post(ATTACH_URL, json={"links": [LINK_A]})

    [error] = response.json()["errors"]
    assert error["error"] == "not_recognised"
    assert STUB_READER_LABEL not in error["readers"]


@pytest.mark.usefixtures("stub_reader", "author")
@pytest.mark.parametrize("link", [" ", "", f"https://stub.example/doc/{'a' * 2048}"])
async def test_a_blank_or_overlong_link_is_refused(client: AsyncClient, link: str) -> None:
    allowed = await client.post(ATTACH_URL, json={"links": [LINK_A]})
    assert allowed.status_code == 200  # positive control: a plain link is accepted

    response = await client.post(ATTACH_URL, json={"links": [link]})

    assert response.status_code == 422


@pytest.mark.usefixtures("stub_reader", "author")
async def test_more_than_twenty_links_are_refused(client: AsyncClient) -> None:
    allowed = await client.post(ATTACH_URL, json={"links": [LINK_A] * 20})
    assert allowed.status_code == 200  # positive control: twenty is accepted

    response = await client.post(ATTACH_URL, json={"links": [LINK_A] * 21})

    assert response.status_code == 422


@pytest.mark.usefixtures("stub_reader", "author")
async def test_deleting_the_document_removes_its_storyboard_row(client: AsyncClient, session: AsyncSession) -> None:
    attached = (await client.post(ATTACH_URL, json={"links": [LINK_A, LINK_B]})).json()["documents"]
    assert len(await get_storyboard_rows(session)) == 2  # positive control: both rows exist

    await soft_delete_document(session, attached[0]["id"])
    await session.commit()

    assert [row.document_id for row in await get_storyboard_rows(session)] == [attached[1]["id"]]


@pytest.mark.usefixtures("stub_reader", "author")
async def test_an_author_without_plugin_use_cannot_attach(client: AsyncClient, session: AsyncSession) -> None:
    await restrict_plugin_use(session, None)

    response = await client.post(ATTACH_URL, json={"links": [LINK_A]})

    assert response.status_code == 403


@pytest.mark.usefixtures("stub_reader", "author")
async def test_an_author_granted_plugin_use_for_storyboard_can_attach(
    client: AsyncClient, session: AsyncSession
) -> None:
    await restrict_plugin_use(session, STORYBOARD_PLUGIN_NAME)

    response = await client.post(ATTACH_URL, json={"links": [LINK_A]})

    assert response.status_code == 200
