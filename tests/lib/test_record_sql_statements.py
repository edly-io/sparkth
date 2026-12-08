"""The ``record_sql_statements`` helper in sparkth.lib.testing, which collects the SQL a block runs."""

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.testing import record_sql_statements


async def test_it_collects_only_the_statements_run_inside_the_block(session: AsyncSession) -> None:
    await session.exec(select(1))

    with record_sql_statements() as statements:
        await session.exec(select(2))
    await session.exec(select(3))

    assert len(statements) == 1
