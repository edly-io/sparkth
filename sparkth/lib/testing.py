"""Shared pytest fixtures, test helpers and test environment for the backend test suite.

This module lives under ``sparkth/lib/`` (rather than in a conftest) so that it
travels with the public library: a plugin extracted into its own repository can
register the same shared fixtures via ``pytest_plugins = ["sparkth.lib.testing"]``
in its own conftest.

Importing this module sets the generic test environment variables as a side
effect, so it must be imported before any ``sparkth.*`` module that reads settings.
Plugin-specific environment (e.g. ``SLACK_*``) belongs in that plugin's own
conftest, not here.
"""

import asyncio
import functools
import os
import sqlite3
import uuid
from functools import cache

# Set test environment variables BEFORE importing app modules.
# This must happen before sparkth/core/config.py calls get_settings(), which caches
# the settings on first use.
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("ANALYTICS_DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("SECRET_KEY", "test-secret-key")
os.environ.setdefault("ENCRYPTION_KEY", "QL9oJuLxl0gKCbJpQgkzrdlsZUmvIVR3Cp0gSPcVLvQ=")
# The shared permission cache is off by default, so a check reads no entry unless a test turns the cache on.
os.environ.setdefault("PERMISSION_CACHE_TTL_SECONDS", "0")

from collections.abc import AsyncGenerator, Awaitable, Callable, Generator, Iterator, Sequence
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Any, Protocol, cast
from unittest.mock import AsyncMock, MagicMock, patch

import aiosqlite
import pytest
from babel.messages.catalog import Catalog
from babel.messages.extract import DEFAULT_KEYWORDS, extract_from_dir
from babel.messages.mofile import write_mo
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from langchain.agents.structured_output import ProviderStrategy
from langchain_core.language_models import LanguageModelInput
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.runnables import Runnable
from langchain_core.tools import BaseTool
from pydantic import BaseModel
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import create_engine, event
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.ext.asyncio import AsyncSession as SQLAlchemyAsyncSession
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, col, select
from sqlmodel.ext.asyncio.session import AsyncSession

import sparkth.core.analytics.db as analytics_db
import sparkth.core.db as core_db
import sparkth.lib.db as db
from sparkth.core.audit.context import audit_context
from sparkth.core.audit.models import AuditEvent
from sparkth.core.audit.types import AuditSystemContext, SystemActor
from sparkth.core.cache import get_cache_service
from sparkth.core.db import dispose_engine, get_engine
from sparkth.core.models.plugin import Plugin, UserPluginPreference
from sparkth.core.models.user import User
from sparkth.core.permissions import PERMISSIONS, PLUGIN_USE, USER_READ
from sparkth.core.permissions.constants import PLUGIN_USER_ROLE, SPARKTH_USER_ROLE
from sparkth.core.permissions.grants import revoke_role
from sparkth.core.permissions.models import (
    Group,
    GroupMembership,
    GroupRoleAssignment,
    Role,
    RoleAssignment,
    RolePermission,
)
from sparkth.core.permissions.roles import create_role
from sparkth.core.permissions.scopes import GLOBAL, PLUGIN, USER, PermissionScope
from sparkth.lib.auth import bind_request_user, get_current_user
from sparkth.lib.i18n import LOCALE_DIRS
from sparkth.lib.llm import create_structured_reply_format
from sparkth.lib.mcp.hooks import MCP_TOOLS
from sparkth.lib.plugins import SparkthPlugin
from sparkth.lib.settings import get_settings
from sparkth.main import app

# The actor the shared role helpers record their role events as, so the audit fixture can leave them out.
_TEST_SETUP_ACTOR = SystemActor(label="test-setup")


@cache
def _get_schema_image() -> bytes:
    """Return a serialized in-memory SQLite database holding the app schema, built once per process."""
    engine = create_engine("sqlite://", poolclass=StaticPool)
    with engine.begin() as conn:
        SQLModel.metadata.create_all(conn, checkfirst=False)
    driver = engine.raw_connection().driver_connection
    assert isinstance(driver, sqlite3.Connection)
    image = driver.serialize()
    engine.dispose()
    return image


@pytest.fixture(autouse=True)
async def _db_schema(monkeypatch: pytest.MonkeyPatch) -> AsyncGenerator[None]:
    """Migrate the in-memory databases on first session use, then dispose them.

    The test ``DATABASE_URL`` and ``ANALYTICS_DATABASE_URL`` are in-memory SQLite
    databases backed by a ``StaticPool``: one connection, one database, for the
    engine's whole lifetime.

    We override the single low-level providers ``sparkth.core.db.open_session`` and
    ``sparkth.core.analytics.db.open_analytics_session`` to create the schema on first use:
    the app database loads a copy of a schema built once per process, the analytics one runs
    ``create_all``. ``session_scope`` / ``analytics_session_scope`` resolve these via module
    attribute at call time, so a single override reaches *every* call path —
    including modules that did ``from sparkth.lib.db import session_scope``. It stays
    lazy: tests that never open a session build no engine and pay nothing.

    Disposing the engines afterwards means the next ``get_engine()`` /
    ``get_analytics_engine()`` rebuilds an empty database; that disposal *is* the
    test isolation, not rollback. A lock per database makes sessions opened at once,
    such as a request's background writes, load the schema only once.
    """
    real_open_session = core_db.open_session
    real_open_analytics_session = analytics_db.open_analytics_session
    schema_created = False
    analytics_schema_created = False
    schema_lock = asyncio.Lock()
    analytics_schema_lock = asyncio.Lock()

    @asynccontextmanager
    async def _open_session(expire_on_commit: bool = False) -> AsyncGenerator[AsyncSession]:
        nonlocal schema_created
        async with schema_lock:
            if not schema_created:
                async with get_engine().connect() as conn:
                    driver = (await conn.get_raw_connection()).driver_connection
                    assert isinstance(driver, aiosqlite.Connection)
                    # aiosqlite runs each call on the connection's own thread, which sqlite3 requires.
                    run_on_connection_thread = cast(Callable[..., Awaitable[None]], driver._execute)
                    await run_on_connection_thread(driver._conn.deserialize, _get_schema_image())
                schema_created = True
        async with real_open_session(expire_on_commit=expire_on_commit) as s:
            yield s

    @asynccontextmanager
    async def _open_analytics_session(expire_on_commit: bool = False) -> AsyncGenerator[SQLAlchemyAsyncSession]:
        nonlocal analytics_schema_created
        async with analytics_schema_lock:
            if not analytics_schema_created:
                from sparkth.core.analytics.models import analytics_metadata

                async with analytics_db.get_analytics_engine().begin() as conn:
                    await conn.run_sync(lambda c: analytics_metadata.create_all(c, checkfirst=False))
                analytics_schema_created = True
        async with real_open_analytics_session(expire_on_commit=expire_on_commit) as s:
            yield s

    monkeypatch.setattr(core_db, "open_session", _open_session)
    monkeypatch.setattr(analytics_db, "open_analytics_session", _open_analytics_session)

    try:
        yield
    finally:
        if schema_created:
            await dispose_engine()
        if analytics_schema_created:
            await analytics_db.dispose_analytics_engine()


@pytest.fixture
async def session() -> AsyncGenerator[AsyncSession, None]:
    """Async session on the shared in-memory database (schema from ``_db_schema``).

    Because the engine uses a ``StaticPool``, every session opened on it — this
    fixture, the request path, or a ``session_scope`` call in background/CLI code —
    shares the same database.
    """
    async with db.session_scope() as s:
        yield s


def _record_statement(statements: list[str], _conn: Any, _cursor: Any, statement: str, *_args: Any) -> None:
    """Append one SQL statement to the list of recorded statements.

    Args:
        statements: The list that receives the statement.
        _conn: The connection that runs the statement. Not used.
        _cursor: The cursor that runs the statement. Not used.
        statement: The SQL statement that is about to run.
        *_args: The remaining arguments of the event. Not used.
    """
    statements.append(statement)


@contextmanager
def record_statements(engine: AsyncEngine | None = None) -> Iterator[list[str]]:
    """Record each SQL statement an engine runs while the block is open.

    The listener is removed when the block exits.

    Args:
        engine: The engine to record. ``None`` records the app engine.

    Yields:
        The list that receives each statement, in the order the engine runs them.
    """
    sync_engine = (get_engine() if engine is None else engine).sync_engine
    statements: list[str] = []
    listener = functools.partial(_record_statement, statements)
    event.listen(sync_engine, "before_cursor_execute", listener)
    try:
        yield statements
    finally:
        event.remove(sync_engine, "before_cursor_execute", listener)


def count_permission_grant_queries(statements: list[str]) -> int:
    """Count the queries that read permission grants among recorded SQL statements.

    A query reads permission grants when it is a ``SELECT`` that reads the role-permission table.

    Args:
        statements: The SQL statements a block recorded, in order.

    Returns:
        How many of them read permission grants.
    """
    return sum(statement.startswith("SELECT") and RolePermission.__tablename__ in statement for statement in statements)


async def grant_permission_at_scope(
    session: AsyncSession,
    user_id: int,
    permission: str,
    permission_scope: PermissionScope,
    scope_object_id: str | None = None,
) -> None:
    """Grant ``permission`` to the user at ``permission_scope`` and ``scope_object_id``, via a role named after it.

    Commits, as creating the role does, so the grant is in place when the call returns.
    """
    role = await make_role(session, permission, [permission])
    assert role.id is not None
    session.add(
        RoleAssignment(user_id=user_id, role_id=role.id, scope=permission_scope.name, scope_object_id=scope_object_id)
    )
    await session.commit()


@pytest.fixture
async def default_user_roles(session: AsyncSession) -> Role:
    """Seed the built-in ``sparkth_user`` and ``plugin_user`` roles and assign both to user 1.

    ``sparkth_user`` holds every permission that can be granted at a user's scope except ``user.read``, which the
    shipped role does not hold, and is assigned at the user's own; ``plugin_user`` holds ``plugin.use`` and is
    assigned at ``global``. Returns the ``sparkth_user`` role.

    Not autouse: a test that creates accounts, or relies on every user holding the role, opts in.
    """
    user_permissions = [
        permission.name
        for permission in PERMISSIONS.iter_values()
        if permission.is_grantable_at(USER) and permission is not USER_READ
    ]
    role = await make_role(session, SPARKTH_USER_ROLE, user_permissions)
    role.is_builtin = True
    session.add(RoleAssignment(user_id=1, role_id=cast(int, role.id), scope=USER.name, scope_object_id="1"))
    plugin_role = await make_role(session, PLUGIN_USER_ROLE, [PLUGIN_USE.name])
    plugin_role.is_builtin = True
    session.add(RoleAssignment(user_id=1, role_id=cast(int, plugin_role.id), scope=GLOBAL.name, scope_object_id=None))
    await session.commit()
    return role


@pytest.fixture
async def existing_user(session: AsyncSession, default_user_roles: Role) -> None:
    """Seed the built-in roles and create the user who holds them.

    For a test that creates an account, such as signing one up. The new account is then a second user,
    and is given the roles for the first time.
    """
    await make_user(session, "existing-user")


async def restrict_plugin_use(session: AsyncSession, plugin_name: str | None) -> None:
    """Take user 1's global built-in plugin role away, then grant ``plugin.use`` at that plugin's scope if named."""
    await revoke_role(1, PLUGIN_USER_ROLE, GLOBAL, None, session)
    if plugin_name is not None:
        await grant_permission_at_scope(session, 1, PLUGIN_USE.name, PLUGIN, plugin_name)
    await session.commit()


async def assert_plugin_use_denied(audit_events: AuditEventsFetcher, plugin_name: str) -> None:
    """Assert the last audit row is a permission denial for ``plugin.use`` at the named plugin's scope."""
    event = (await audit_events())[-1]
    assert (event.category, event.action, event.target_id, event.error_detail) == (
        "permission",
        "denied",
        "plugin.use",
        f"scope=plugin:{plugin_name}",
    )


async def grant_global_permission(session: AsyncSession, user_id: int, permission: str) -> None:
    """Grant ``permission`` to the user globally, through a role named after it."""
    await grant_permission_at_scope(session, user_id, permission, GLOBAL)


async def make_user(session: AsyncSession, username: str) -> User:
    """Create and flush a user named ``username`` with a placeholder password."""
    user = User(name="T", username=username, email=f"{username}@example.com", hashed_password="x")
    session.add(user)
    await session.flush()
    return user


async def create_plugin(session: AsyncSession, name: str, enabled: bool = True) -> Plugin:
    """Create and commit a plugin row named ``name``, switched on system-wide unless ``enabled`` is false."""
    plugin = Plugin(name=name, enabled=enabled)
    session.add(plugin)
    await session.commit()
    await session.refresh(plugin)
    return plugin


async def make_role(session: AsyncSession, name: str, permissions: list[str]) -> Role:
    """Create a role named ``name`` that holds each of ``permissions``, the way the role engine grants them, and commit.

    The role and each grant record their audit events as the test-setup actor, which the shared audit
    fixture leaves out, so a test sees only the events its own action records. A permission that is
    not registered raises ``PermissionNotFound``.
    """
    with audit_context(AuditSystemContext(actor=_TEST_SETUP_ACTOR)):
        return await create_role(name, None, session, permissions=permissions)


async def add_role_assignment(
    session: AsyncSession, user: User, role: Role, scope: str, scope_object_id: str | None
) -> RoleAssignment:
    """Assign ``role`` to ``user`` at ``scope`` and ``scope_object_id``."""
    assert user.id is not None and role.id is not None
    assignment = RoleAssignment(user_id=user.id, role_id=role.id, scope=scope, scope_object_id=scope_object_id)
    session.add(assignment)
    await session.flush()
    return assignment


async def add_group_role_assignment(
    session: AsyncSession, group_name: str, role: Role, scope: str, scope_object_id: str | None
) -> GroupRoleAssignment:
    """Create a group and assign a role to it.

    Args:
        session: The database session to write with.
        group_name: The new group's name.
        role: The role to assign.
        scope: The scope kind to assign it at.
        scope_object_id: The object within that scope, or ``None`` for an objectless scope.

    Returns:
        The group's new role assignment.
    """
    group = Group(name=group_name)
    session.add(group)
    await session.flush()
    assert group.id is not None and role.id is not None
    assignment = GroupRoleAssignment(group_id=group.id, role_id=role.id, scope=scope, scope_object_id=scope_object_id)
    session.add(assignment)
    await session.flush()
    return assignment


async def grant_permissions(
    session: AsyncSession, user: User, permissions: list[str], scope: str, scope_object_id: str | None
) -> None:
    """Give ``user`` a new role holding ``permissions`` at ``scope`` and ``scope_object_id``, and commit."""
    role = await make_role(session, f"role_{uuid.uuid4().hex[:8]}", permissions)
    await add_role_assignment(session, user, role, scope, scope_object_id)
    await session.commit()


async def make_user_with_permissions(
    session: AsyncSession,
    permissions: list[str],
    scope: str = GLOBAL.name,
    scope_object_id: str | None = None,
) -> User:
    """Create a user who holds ``permissions`` at ``scope`` and ``scope_object_id``, globally by default."""
    user = await make_user(session, f"user_{uuid.uuid4().hex[:8]}")
    await grant_permissions(session, user, permissions, scope, scope_object_id)
    return user


async def assign_through_group(
    session: AsyncSession, user: User, role: Role, scope: str, scope_object_id: str | None
) -> tuple[GroupMembership, GroupRoleAssignment]:
    """Grant ``role`` at ``scope`` and ``scope_object_id`` to a new group that ``user`` belongs to.

    Returns the user's membership of the group and the group's role assignment.
    """
    group = Group(name=f"grp-{user.username}-{role.name}-{scope}-{scope_object_id}")
    session.add(group)
    await session.flush()
    assert group.id is not None and user.id is not None and role.id is not None
    membership = GroupMembership(user_id=user.id, group_id=group.id)
    assignment = GroupRoleAssignment(group_id=group.id, role_id=role.id, scope=scope, scope_object_id=scope_object_id)
    session.add(membership)
    session.add(assignment)
    await session.flush()
    return membership, assignment


# What the audit_events fixture yields: awaited to fetch the rows on demand.
AuditEventsFetcher = Callable[[], Awaitable[list[AuditEvent]]]


@pytest.fixture
def audit_events(session: AsyncSession) -> AuditEventsFetcher:
    """Fetch the audit rows in insertion order, leaving out those the shared role helpers recorded.

    Shared by every audit-capture test (core wrapper, chat provider seam, RAG
    agent tools, MCP server), so the query lives once. Returns a coroutine
    factory rather than a snapshot because tests read the rows *after* driving
    the code under test. Rows recorded as the test-setup actor, which the shared
    helpers create roles and grants as, are not returned; any other row is.
    """

    async def _fetch() -> list[AuditEvent]:
        result = await session.exec(
            select(AuditEvent)
            .where(col(AuditEvent.actor_label).is_distinct_from(_TEST_SETUP_ACTOR.label))
            .order_by(col(AuditEvent.id))
        )
        return list(result.all())

    return _fetch


@pytest.fixture
async def analytics_session() -> AsyncGenerator[SQLAlchemyAsyncSession, None]:
    """Async session on the shared in-memory **analytics** database (schema from ``_db_schema``).

    Mirrors the app ``session`` fixture but bound to the analytics engine. Isolation
    comes from ``_db_schema`` disposing the in-memory analytics engine after each test,
    not from rollback. Because the analytics engine uses a ``StaticPool``, the request
    handler's ``get_analytics_session`` and this fixture share the same database, so a
    row the handler commits is visible to assertions here.
    """
    async with db.analytics_session_scope() as s:
        yield s


@pytest.fixture
async def client(session: AsyncSession) -> AsyncGenerator[AsyncClient]:
    """
    Similar to TestClient, but for async requests.
    """
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as async_client:
        # Use a context manager to ensure that it gets closed after use
        yield async_client


@pytest.fixture
async def current_user(client: AsyncClient) -> AsyncGenerator[User, None]:
    """
    Create a test user and login with this user in all views.

    Binds the user as ``get_current_user`` does: as the audit actor and for `current_user_id`.
    """
    transport = cast(ASGITransport, client._transport)
    app_instance = cast(FastAPI, transport.app)
    user = User(
        id=1,
        name="Test User",
        username="testuser",
        email="test@example.com",
        hashed_password="fakehashedpassword",
    )

    async def override_user() -> User:
        bind_request_user(user)
        return user

    app_instance.dependency_overrides[get_current_user] = override_user
    yield user
    app_instance.dependency_overrides.pop(get_current_user, None)


async def _resolve_logged_in_user(user: User) -> User:
    """Bind ``user`` as the request's actor and return it."""
    bind_request_user(user)
    return user


def login_as(client: AsyncClient, user: User) -> None:
    """Make every request from ``client`` run as ``user``.

    The route sees a detached copy of ``user`` (id, name, username, email, password hash) and
    binds it as the authenticated user, so audit events name it as the actor. The override
    lasts until the test ends.
    """
    transport = cast(ASGITransport, client._transport)
    app_instance = cast(FastAPI, transport.app)
    snapshot = User(
        id=user.id,
        name=user.name,
        username=user.username,
        email=user.email,
        hashed_password=user.hashed_password,
    )
    app_instance.dependency_overrides[get_current_user] = functools.partial(_resolve_logged_in_user, snapshot)


@pytest.fixture(autouse=True)
def _stub_send_verification_email() -> Generator[Any, None, None]:
    """Stub the verification email sender so tests don't hit SMTP.

    Tests that need to assert on send arguments use their own `with patch(...)`
    inside the test body — the inner patch supersedes this autouse stub.
    """
    with patch("sparkth.api.v1.auth.send_verification_email", new_callable=AsyncMock) as stub:
        yield stub


@pytest.fixture(autouse=True)
def _reset_cache_service() -> Generator[None, None, None]:
    """Clear the get_cache_service lru_cache after each test.

    CacheService holds a Redis connection bound to the event loop that was
    current when connect() first ran.  With per-test (function-scoped) event
    loops each test gets a new loop, but the cached CacheService still holds a
    connection from the previous (now-closed) loop.  When that stale connection
    tries to disconnect it calls self._writer.close() → loop.call_soon() on the
    closed loop → RuntimeError that is not caught by `except RedisError`.

    Clearing the lru_cache forces a fresh CacheService (self._redis = None) for
    every test so the connection is always made in the current loop.
    """
    yield

    get_cache_service.cache_clear()


@pytest.fixture(autouse=True)
def _clear_dependency_overrides() -> Generator[None]:
    """
    Clear all application dependency overrides, just in case some things linger around.
    """
    yield
    app.dependency_overrides.clear()


@pytest.fixture(scope="session", autouse=True)
def shipped_locale_dirs() -> Generator[tuple[Path, ...]]:
    """Detach the shipped catalog directories for the whole test session.

    Compiled ``.mo`` files on a developer's machine (``make i18n.compile``)
    must not leak into assertions written against the English source fallback.
    A test asserts on an actual translation by injecting its own catalog with
    ``translation_catalog``. Yields the detached directories so
    registration-at-import can still be asserted against the snapshot.
    """
    shipped = tuple(LOCALE_DIRS.iter_values())
    for locale_dir in shipped:
        LOCALE_DIRS.remove(locale_dir)
    yield shipped
    for locale_dir in shipped:
        LOCALE_DIRS.add_item(locale_dir)


class AddTranslation(Protocol):
    """The factory the ``translation_catalog`` fixture returns."""

    def __call__(self, message: str, translation: str, locale: str = "es") -> None: ...


@pytest.fixture
def translation_catalog(tmp_path: Path) -> Generator[AddTranslation]:
    """Factory registering compiled single-message catalogs on ``LOCALE_DIRS``.

    Call ``translation_catalog(message, translation, locale="es")`` for each
    translation the test needs, then render under the target locale (via
    ``sparkth.core.i18n.locale_context`` or an ``Accept-Language`` header) to
    observe it. Each call compiles its catalog into a fresh directory under
    ``tmp_path``, so the (locale, registered dirs) catalog cache never serves a
    stale entry; teardown unregisters every directory.
    """
    registered: list[Path] = []

    def add_translation(message: str, translation: str, locale: str = "es") -> None:
        catalog = Catalog(locale=locale, domain="messages")
        catalog.add(message, translation)
        locale_dir = tmp_path / f"catalog{len(registered)}"
        mo_dir = locale_dir / locale / "LC_MESSAGES"
        mo_dir.mkdir(parents=True)
        with open(mo_dir / "messages.mo", "wb") as mo_file:
            write_mo(mo_file, catalog)
        LOCALE_DIRS.add_item(locale_dir)
        registered.append(locale_dir)

    yield add_translation

    for locale_dir in registered:
        LOCALE_DIRS.remove(locale_dir)


def get_marked_messages(directory: Path) -> set[str]:
    """Return the messages marked for translation in ``directory``'s modules, as ``make i18n.extract`` finds
    them: with ``lazy_gettext`` and ``gettext_noop`` as markers, and skipping test directories."""
    keywords = {**DEFAULT_KEYWORDS, "lazy_gettext": None, "gettext_noop": None}
    messages: set[str] = set()
    for _, _, message, *_ in extract_from_dir(
        str(directory), keywords=keywords, directory_filter=lambda path: Path(path).name != "tests"
    ):
        # A plural message comes back as a tuple of its forms.
        messages.update((message,) if isinstance(message, str) else message)
    return messages


def schema_property_names(schema: dict[str, Any]) -> set[str]:
    """Return every property name anywhere in a JSON schema, including ``$defs`` and nested objects."""
    names: set[str] = set()
    for key, value in schema.items():
        if key == "properties" and isinstance(value, dict):
            names |= set(value)
        children = value.values() if isinstance(value, dict) else value if isinstance(value, list) else []
        names |= set().union(*(schema_property_names(c) for c in children if isinstance(c, dict)))
    return names


def tool_input_property_names(plugin: SparkthPlugin) -> set[str]:
    """Return every property name in the input schemas of the MCP tools ``plugin`` registered."""
    schemas = [tool.input_schema for owner, tool in MCP_TOOLS.iter_items() if owner is plugin]
    return set().union(*(schema_property_names(schema) for schema in schemas))


def get_optional_properties(schema: Any, path: str = "") -> list[str]:
    """Get the properties of ``schema``, and of every object inside it, that the schema does not require.

    Args:
        schema: A JSON schema, or a part of one.
        path: Where ``schema`` sits in the whole schema.

    Returns:
        The path of each property that is not required.
    """
    if isinstance(schema, list):
        return [
            optional
            for position, part in enumerate(schema)
            for optional in get_optional_properties(part, f"{path}[{position}]")
        ]
    if not isinstance(schema, dict):
        return []
    required = schema.get("required", [])
    own = [f"{path}.{name}" for name in schema.get("properties", {}) if name not in required]
    inside = [optional for key, part in schema.items() for optional in get_optional_properties(part, f"{path}/{key}")]
    return own + inside


def get_native_schema(schema: type[BaseModel]) -> dict[str, Any]:
    """Get the JSON schema a provider that gives the structured reply natively is sent for ``schema``."""
    strategy = create_structured_reply_format(schema, True)
    assert isinstance(strategy, ProviderStrategy)
    kwargs: dict[str, Any] = strategy.to_model_kwargs()
    native_schema: dict[str, Any] = kwargs["response_format"]["json_schema"]["schema"]
    return native_schema


def get_wire_schema(schema: type[BaseModel]) -> dict[str, Any]:
    """Get the JSON schema that Anthropic is sent for ``schema``, after its own conversion of the native schema."""
    # Private to langchain-anthropic: imported here so that a rename fails only the tests that use this helper.
    from langchain_anthropic.chat_models import _convert_to_anthropic_output_config_format

    converted: dict[str, Any] = _convert_to_anthropic_output_config_format(get_native_schema(schema))
    wire_schema: dict[str, Any] = converted["schema"]
    return wire_schema


def mock_http_session(body: str, status: int = 200) -> MagicMock:
    """An aiohttp ``ClientSession`` stand-in whose ``request`` answers ``status`` with ``body``.

    Install it with ``patch("sparkth.lib.http.ClientSession", return_value=mock_http_session(...))``.
    """
    response = AsyncMock()
    response.status = status
    response.text = AsyncMock(return_value=body)
    response.__aenter__.return_value = response
    response.__aexit__.return_value = None

    session = MagicMock()
    session.request.return_value = response
    session.closed = False
    session.close = AsyncMock()
    return session


async def seed_plugin_settings(
    session: AsyncSession, plugin_name: str, config: dict[str, Any] | None, user_id: int = 1
) -> None:
    """Commit a plugin row, a user with ``user_id`` and, unless ``config`` is None, that user's settings."""
    plugin = Plugin(name=plugin_name, enabled=True)
    user = User(
        id=user_id,
        name="U",
        username=f"user{user_id}",
        email=f"user{user_id}@example.com",
        hashed_password="x",
    )
    session.add_all([plugin, user])
    await session.commit()
    if config is not None:
        session.add(UserPluginPreference(user_id=user_id, plugin_id=cast(int, plugin.id), config=config))
        await session.commit()


class FakeRedis:
    """In-memory stand-in for the Redis client, recording values and the TTLs they were set with."""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}
        self.ttls: dict[str, int | None] = {}

    async def get(self, key: str) -> str | None:
        return self.store.get(key)

    async def set(self, key: str, value: str, ex: int | None = None, nx: bool = False) -> bool | None:
        if nx and key in self.store:
            return None
        self.store[key] = value
        self.ttls[key] = ex
        return True

    async def delete(self, key: str) -> int:
        self.ttls.pop(key, None)
        return 1 if self.store.pop(key, None) is not None else 0


class ScriptedChatModel(GenericFakeChatModel):
    """A chat model that replies with its scripted ``messages`` in order and accepts any tool binding.

    Each model call consumes the next scripted reply, so ``next(model.messages)`` shows the first
    reply no call reached.
    """

    def bind_tools(
        self, tools: Sequence[dict[str, Any] | type | Callable[..., Any] | BaseTool], **kwargs: Any
    ) -> Runnable[LanguageModelInput, AIMessage]:
        return cast(Runnable[LanguageModelInput, AIMessage], self)


@pytest.fixture
def shared_cache_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """Turn the shared permission cache on, with a TTL of 60 seconds."""
    monkeypatch.setattr(get_settings(), "PERMISSION_CACHE_TTL_SECONDS", 60)


@pytest.fixture(autouse=True)
def fake_redis(monkeypatch: pytest.MonkeyPatch) -> FakeRedis:
    """Route the shared cache service to an in-memory Redis, for every test.

    A test that installs its own Redis afterwards wins.

    Args:
        monkeypatch: The patcher that restores the previous client after the test.

    Returns:
        The in-memory Redis the shared cache service reads and writes.
    """
    settings = get_settings()
    fake = FakeRedis()
    monkeypatch.setattr(get_cache_service(settings.REDIS_URL, settings.REDIS_KEY_TTL), "_redis", fake)
    return fake


@pytest.fixture
def refuse_redis_writes(fake_redis: FakeRedis, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the in-memory Redis refuse every value it is asked to store.

    Args:
        fake_redis: The in-memory Redis that refuses the values.
        monkeypatch: The patcher that restores the write after the test.
    """
    monkeypatch.setattr(fake_redis, "set", AsyncMock(side_effect=RedisConnectionError("Connection refused")))
