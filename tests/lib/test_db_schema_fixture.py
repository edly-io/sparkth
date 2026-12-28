"""The ``_db_schema`` fixture in sparkth.lib.testing, which gives each test its database schema."""

import asyncio

import pytest
from sqlalchemy import text
from sqlmodel import select

import sparkth.lib.testing as testing
from sparkth.core.analytics.db import get_analytics_engine
from sparkth.lib.db import analytics_session_scope, session_scope
from sparkth.lib.testing import record_statements


async def _query_in_a_session() -> None:
    async with session_scope() as session:
        await session.exec(select(1))


async def _query_in_an_analytics_session() -> None:
    async with analytics_session_scope() as session:
        await session.execute(text("SELECT 1"))


async def test_sessions_opened_at_once_load_the_schema_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two sessions opened together load the schema once."""
    real_image = testing._get_schema_image
    loads: list[bytes] = []

    def counting_image() -> bytes:
        loads.append(real_image())
        return loads[-1]

    monkeypatch.setattr(testing, "_get_schema_image", counting_image)

    await asyncio.gather(_query_in_a_session(), _query_in_a_session())

    assert len(loads) == 1


async def test_analytics_sessions_opened_at_once_create_the_schema_once() -> None:
    """Two analytics sessions opened together create the schema once."""
    with record_statements(get_analytics_engine()) as statements:
        await asyncio.gather(_query_in_an_analytics_session(), _query_in_an_analytics_session())

    assert len([s for s in statements if "CREATE TABLE raw_events " in s]) == 1
