"""A conversation is an object of the ``conversation`` scope, nested under its owner's ``user`` scope."""

from typing import cast

import pytest
from httpx import AsyncClient
from sqlmodel import col, update
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.models import User
from sparkth.lib.permissions import can, get_permission_scope_objects
from sparkth.lib.permissions.scopes import GLOBAL, USER, PermissionScope
from sparkth.lib.testing import grant_permission_at_scope, make_user
from sparkth.plugins.compose.models import Conversation
from sparkth.plugins.compose.permissions import CONVERSATION, CONVERSATION_READ
from sparkth.plugins.compose.service import ComposeService
from sparkth.plugins.compose.tests.helpers import seed_conversation

OTHER_USER_ID = 2


async def test_a_conversation_carries_its_owners_scope_path(session: AsyncSession) -> None:
    owner = await make_user(session, "owner")
    assert owner.id is not None
    conversation = Conversation(user_id=owner.id, provider="openai", model="gpt-4o")
    session.add(conversation)
    await session.flush()

    assert conversation.parent_scope_path == f"user:{owner.id}"
    assert conversation.scope_path == f"user:{owner.id}/conversation:{conversation.uuid}"


async def test_an_explicit_parent_scope_path_is_kept(session: AsyncSession) -> None:
    owner = await make_user(session, "owner")
    other = await make_user(session, "other")
    assert owner.id is not None
    conversation = Conversation(
        user_id=owner.id, provider="openai", model="gpt-4o", parent_scope_path=f"user:{other.id}"
    )
    session.add(conversation)
    await session.flush()

    assert conversation.parent_scope_path == f"user:{other.id}"


async def test_a_stored_conversation_keeps_its_scope_path(session: AsyncSession) -> None:
    owner = await make_user(session, "owner")
    assert owner.id is not None
    owner_id = owner.id
    conversation = await ComposeService().create_conversation(
        session, user_id=owner_id, llm_config_id=None, provider="openai", model="gpt-4o"
    )
    conversation_id = conversation.id
    session.expire_all()

    reloaded = await session.get(Conversation, conversation_id)

    assert reloaded is not None
    assert reloaded.scope_path == f"user:{owner_id}/conversation:{reloaded.uuid}"


@pytest.mark.parametrize(
    ("grant_at", "expected"),
    [
        ("conversation", True),
        ("owner", True),
        ("global", True),
        ("other_conversation", False),
        ("third_user", False),
        ("none", False),
    ],
)
async def test_which_grants_reach_the_conversation(session: AsyncSession, grant_at: str, expected: bool) -> None:
    owner = await make_user(session, "owner")
    third = await make_user(session, "third")
    caller = await make_user(session, "caller")
    assert owner.id is not None
    assert caller.id is not None
    service = ComposeService()
    conversation = await service.create_conversation(
        session, user_id=owner.id, llm_config_id=None, provider="openai", model="gpt-4o"
    )
    other = await service.create_conversation(
        session, user_id=owner.id, llm_config_id=None, provider="openai", model="gpt-4o"
    )
    grants: dict[str, tuple[PermissionScope, str | None] | None] = {
        "conversation": (CONVERSATION, str(conversation.uuid)),
        "owner": (USER, str(owner.id)),
        "global": (GLOBAL, None),
        "other_conversation": (CONVERSATION, str(other.uuid)),
        "third_user": (USER, str(third.id)),
        "none": None,
    }
    grant = grants[grant_at]
    if grant is not None:
        await grant_permission_at_scope(session, caller.id, CONVERSATION_READ.name, grant[0], grant[1])
    await session.commit()

    allowed = await can(caller, CONVERSATION_READ, CONVERSATION, conversation.scope_path, session)

    assert allowed is expected


async def test_an_unsaved_conversation_sits_under_its_owner() -> None:
    conversation = Conversation(user_id=7, provider="openai", model="gpt-4o")

    assert conversation.scope_path == f"user:7/conversation:{conversation.uuid}"


async def test_a_conversation_stored_without_a_parent_path_stays_reachable_by_its_owner_grant(
    session: AsyncSession,
) -> None:
    owner = await make_user(session, "owner")
    caller = await make_user(session, "caller")
    assert owner.id is not None
    assert caller.id is not None
    owner_id = owner.id
    conversation = await ComposeService().create_conversation(
        session, user_id=owner_id, llm_config_id=None, provider="openai", model="gpt-4o"
    )
    conversation_id = conversation.id
    await session.exec(
        update(Conversation).where(col(Conversation.id) == conversation_id).values(parent_scope_path=None)
    )
    await grant_permission_at_scope(session, caller.id, CONVERSATION_READ.name, USER, str(owner_id))
    await session.commit()
    session.expire(conversation)

    reloaded = await session.get(Conversation, conversation_id)

    assert reloaded is not None
    assert reloaded.parent_scope_path is None
    assert reloaded.scope_path == f"user:{owner_id}/conversation:{reloaded.uuid}"
    assert await can(caller, CONVERSATION_READ, CONVERSATION, reloaded.scope_path, session)


async def test_an_upper_case_conversation_id_resolves_to_the_same_stored_path(session: AsyncSession) -> None:
    owner = await make_user(session, "owner")
    conversation = Conversation(user_id=cast(int, owner.id), provider="openai", model="gpt-4o")
    session.add(conversation)
    await session.flush()
    canonical = str(conversation.uuid)

    scope_objects = await get_permission_scope_objects(CONVERSATION, [canonical, canonical.upper()], session)

    assert [(found.scope_object_id, found.scope_path) for found in scope_objects] == [
        (canonical, f"user:{owner.id}/conversation:{canonical}"),
        (canonical.upper(), f"user:{owner.id}/conversation:{canonical}"),
    ]


async def test_a_conversation_stored_without_a_parent_path_resolves_under_its_owner(session: AsyncSession) -> None:
    owner = await make_user(session, "owner")
    conversation = Conversation(user_id=cast(int, owner.id), provider="openai", model="gpt-4o")
    session.add(conversation)
    await session.flush()
    scope_id = conversation.scope_id
    owner_id = owner.id
    await session.exec(
        update(Conversation).where(col(Conversation.id) == conversation.id).values(parent_scope_path=None)
    )
    session.expire_all()

    [found] = await get_permission_scope_objects(CONVERSATION, [scope_id], session)

    assert found.scope_path == f"user:{owner_id}/conversation:{scope_id}"


async def test_the_probe_agrees_with_the_conversation_route(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    own_uuid = await seed_conversation(session, cast(int, current_user.id))
    other_uuid = await seed_conversation(session, OTHER_USER_ID)
    checks = [
        {"permission": CONVERSATION_READ.name, "scope": CONVERSATION.name, "scope_object_id": conversation_uuid}
        for conversation_uuid in (own_uuid, other_uuid)
    ]

    response = await client.post("/api/v1/permissions/can/batch", json=checks)

    assert [item["allowed"] for item in response.json()] == [True, False]
    assert (await client.get(f"/api/v1/compose/conversations/{own_uuid}")).status_code == 200
    assert (await client.get(f"/api/v1/compose/conversations/{other_uuid}")).status_code == 403


async def test_the_probe_agrees_with_the_conversation_route_for_an_upper_case_uuid(
    client: AsyncClient, session: AsyncSession, current_user: User
) -> None:
    own_uuid = (await seed_conversation(session, cast(int, current_user.id))).upper()
    other_uuid = (await seed_conversation(session, OTHER_USER_ID)).upper()
    checks = [
        {"permission": CONVERSATION_READ.name, "scope": CONVERSATION.name, "scope_object_id": conversation_uuid}
        for conversation_uuid in (own_uuid, other_uuid)
    ]

    response = await client.post("/api/v1/permissions/can/batch", json=checks)

    assert [item["allowed"] for item in response.json()] == [True, False]
    assert (await client.get(f"/api/v1/compose/conversations/{own_uuid}")).status_code == 200
    assert (await client.get(f"/api/v1/compose/conversations/{other_uuid}")).status_code == 403
