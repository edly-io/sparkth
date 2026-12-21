from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.ext.asyncio import AsyncSession as SQLAlchemyAsyncSession
from sqlalchemy.orm import Session as SQLAlchemySession
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.config import get_settings
from sparkth.core.constants import AFTER_COMMIT_HANDLERS_KEY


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


AfterCommitHandler = Callable[[], Awaitable[None]]


class AppSession(AsyncSession):
    """The database session of the app, which awaits its after-commit handlers once it commits.

    - A commit that raises awaits no handler and the exception propagates.
    - A rollback awaits no handler.
    - Handlers stay registered, so every later commit awaits them again.
    - A handler must not raise: it handles and logs its own errors.
    - A handler that raises makes the commit raise that error, although the data is already committed.
    - The handlers registered after the one that raised are not awaited for that commit.

    A commit made by leaving an ``async with session.begin():`` block does not pass through ``commit()``, so it
    awaits no handler.
    """

    async def commit(self) -> None:
        """Commit the transaction, then await each handler in the order it was registered."""
        await super().commit()
        for handler in self.info.get(AFTER_COMMIT_HANDLERS_KEY, []):
            await handler()


def add_after_commit_handler(handler: AfterCommitHandler, session: SQLAlchemyAsyncSession | SQLAlchemySession) -> None:
    """Register a handler that the session awaits after each of its commits.

    Registering a handler the session already holds does nothing. The handler must not raise: it handles and logs
    its own errors. When it raises, the commit raises that error after the data is committed, and the handlers
    registered after it are not awaited.

    Args:
        handler: The async function to await after a commit, which handles and logs its own errors.
        session: The session to register it on, either the async session or its sync session.
    """
    handlers: list[AfterCommitHandler] = session.info.setdefault(AFTER_COMMIT_HANDLERS_KEY, [])
    if handler not in handlers:
        handlers.append(handler)


# Lazily-built singleton async engine. Built on first `get_engine()` call rather
# than at import time so that (a) importing `sparkth.core.db` has no side effects and
# (b) tests can swap in their own engine before the real one is ever created.
_engine: AsyncEngine | None = None


def get_engine() -> AsyncEngine:
    """Return the process-wide async engine, building it on first use.

    All database access goes through this provider (via `sparkth.lib.db.session_scope`
    / `get_async_session`) rather than a module-level constant, so the engine can
    be resolved at call time — which is what lets the test suite inject a
    throwaway per-test engine.
    """
    global _engine
    if _engine is None:
        _engine = _create_engine(get_settings().DATABASE_URL)
    return _engine


@asynccontextmanager
async def open_session(expire_on_commit: bool = False) -> AsyncGenerator[AppSession, None]:
    """Open an :class:`AppSession` bound to the engine from :func:`get_engine`.

    This is the single low-level session provider that :func:`sparkth.lib.db.session_scope`
    delegates to. Application code should use ``session_scope`` (or the
    ``get_async_session`` dependency), not this directly.

    It is kept as a dedicated seam so the test suite can override this one function —
    ``session_scope`` resolves it via module attribute at call time, so a single
    override reaches every caller, including modules that did
    ``from sparkth.lib.db import session_scope``.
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
