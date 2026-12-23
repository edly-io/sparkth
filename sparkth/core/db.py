from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.ext.asyncio import AsyncSession as SQLAlchemyAsyncSession
from sqlalchemy.orm import Session as SQLAlchemySession
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.config import get_settings
from sparkth.core.constants import AFTER_COMMIT_HANDLERS_KEY, BEFORE_COMMIT_HANDLERS_KEY


def _get_async_database_url(url: str) -> str:
    """Convert database URL to use async driver."""
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+asyncpg://")
    elif url.startswith("sqlite://"):
        return url.replace("sqlite://", "sqlite+aiosqlite://")
    return url


def _create_engine(url: str) -> AsyncEngine:
    """Build an async engine from a database URL, applying a connection pool for non-SQLite backends."""
    async_url = _get_async_database_url(url)
    pool_kwargs = dict(pool_size=3, max_overflow=2, pool_recycle=1800) if not async_url.startswith("sqlite") else {}
    return create_async_engine(async_url, echo=False, pool_pre_ping=True, **pool_kwargs)


CommitHandler = Callable[[], Awaitable[object]]


class AppSession(AsyncSession):
    """The database session of the app, which awaits its before-commit and after-commit handlers when it commits.

    A commit flushes, awaits the before-commit handlers, commits, then awaits the after-commit handlers.
    - Each list of handlers is awaited in the order of registration.
    - A flush that raises awaits no handler and the exception propagates.
    - A commit that raises after the flush awaits no after-commit handler and the exception propagates.
    - A rollback awaits no handler.
    - Handlers stay registered, so every later commit awaits them again.
    - A handler must not raise: it handles and logs its own errors.
    - A before-commit handler that raises makes the commit raise that error, with nothing committed.
    - An after-commit handler that raises makes the commit raise that error, although the data is already committed.
    - The handlers after the one that raised are not awaited for that commit.

    A commit made by leaving an ``async with session.begin():`` block does not pass through ``commit()``, so it
    awaits no handler.
    """

    async def commit(self) -> None:
        """Flush, await each before-commit handler, commit the transaction, then await each after-commit handler.

        Each list of handlers is awaited in the order of registration. A flush that raises awaits no handler.
        """
        await self.flush()
        for handler in self.info.get(BEFORE_COMMIT_HANDLERS_KEY, []):
            await handler()
        await super().commit()
        for handler in self.info.get(AFTER_COMMIT_HANDLERS_KEY, []):
            await handler()


def _add_commit_handler(
    handler: CommitHandler, handlers_key: str, session: SQLAlchemyAsyncSession | SQLAlchemySession
) -> None:
    """Register a handler in one of the session's lists of commit handlers.

    Registering a handler the list already holds does nothing.

    Args:
        handler: The async function to add to the list.
        handlers_key: The key of the list in the session's ``info``.
        session: The session to register it on, either the async session or its sync session.
    """
    handlers: list[CommitHandler] = session.info.setdefault(handlers_key, [])
    if handler not in handlers:
        handlers.append(handler)


def add_before_commit_handler(handler: CommitHandler, session: SQLAlchemyAsyncSession | SQLAlchemySession) -> None:
    """Register a handler that the session awaits before each of its commits, once the flush is done.

    Registering a handler the session already holds as a before-commit handler does nothing. The handler must not
    raise: it handles and logs its own errors. When it raises, the commit raises that error with nothing committed,
    and the handlers after it are not awaited.

    Args:
        handler: The async function to await before a commit, which handles and logs its own errors.
        session: The session to register it on, either the async session or its sync session.
    """
    _add_commit_handler(handler, BEFORE_COMMIT_HANDLERS_KEY, session)


def add_after_commit_handler(handler: CommitHandler, session: SQLAlchemyAsyncSession | SQLAlchemySession) -> None:
    """Register a handler that the session awaits after each of its commits.

    Registering a handler the session already holds as an after-commit handler does nothing. The handler must not
    raise: it handles and logs its own errors. When it raises, the commit raises that error after the data is
    committed, and the handlers registered after it are not awaited.

    Args:
        handler: The async function to await after a commit, which handles and logs its own errors.
        session: The session to register it on, either the async session or its sync session.
    """
    _add_commit_handler(handler, AFTER_COMMIT_HANDLERS_KEY, session)


# Lazily-built singleton async engine. Built on first `get_engine()` call rather
# than at import time so that (a) importing `sparkth.core.db` has no side effects and
# (b) tests can swap in their own engine before the real one is ever created.
_engine: AsyncEngine | None = None


def get_engine() -> AsyncEngine:
    """Return the process-wide async engine, building it on first use.

    All database access reaches the engine through this function, by way of the public session API, and not through
    a module-level constant. The engine is resolved when the function is called, so the test suite can put in its
    own engine for each test.

    Returns:
        The process-wide async engine.
    """
    global _engine
    if _engine is None:
        _engine = _create_engine(get_settings().DATABASE_URL)
    return _engine


@asynccontextmanager
async def open_session(expire_on_commit: bool = False) -> AsyncGenerator[AppSession, None]:
    """Open the app's database session on the shared, process-wide engine.

    Use it as an ``async with`` context: the session is closed when the block exits. A commit flushes,
    awaits the session's before-commit handlers, commits, then awaits its after-commit handlers.

    This is the single low-level session provider underneath the public session API. Application code and plugins
    take their session from that API, both outside a request and through the request dependency, and do not call
    this function directly.

    It is a separate function because the test suite replaces it. The public session API looks it up each time it
    is called, so one replacement reaches every caller, including a caller that imported the public helper by value.

    Args:
        expire_on_commit: Whether the session expires its loaded objects after a commit. Defaults to False.

    Yields:
        The open app database session.
    """
    async with AppSession(get_engine(), expire_on_commit=expire_on_commit) as session:
        yield session


async def dispose_engine() -> None:
    """Dispose the singleton engine and reset it, so the next `get_engine()` rebuilds.

    Used at test-session teardown to close the engine's connection pool (and, for
    aiosqlite, let its worker thread exit so the interpreter doesn't hang).
    """
    global _engine
    if _engine is not None:
        await _engine.dispose()
        _engine = None
