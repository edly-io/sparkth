"""The statement recorder of the shared test helpers."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession as SQLAlchemyAsyncSession
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.analytics.db import get_analytics_engine
from sparkth.lib.testing import record_statements


async def test_records_the_statements_the_app_engine_runs_in_order(session: AsyncSession) -> None:
    with record_statements() as statements:
        await session.exec(select(1))
        await session.exec(select(2))

    assert len(statements) == 2
    assert statements[0] != statements[1]
    assert "1" in statements[0]
    assert "2" in statements[1]


async def test_stops_recording_when_the_block_exits(session: AsyncSession) -> None:
    with record_statements() as statements:
        await session.exec(select(1))
    await session.exec(select(2))

    assert len(statements) == 1


async def test_records_the_engine_it_is_given(session: AsyncSession, analytics_session: SQLAlchemyAsyncSession) -> None:
    with record_statements(get_analytics_engine()) as statements:
        await session.exec(select(1))
        await analytics_session.execute(text("SELECT 2"))

    assert len(statements) == 1
    assert "2" in statements[0]
