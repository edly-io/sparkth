from alembic.runtime.migration import MigrationContext
from sqlalchemy import Column, Enum, String
from sqlalchemy.dialects.postgresql import ENUM
from sqlalchemy.types import TypeEngine

from sparkth.core.schema_compare import compare_type


def _compare(inspected_type: TypeEngine[str], metadata_type: TypeEngine[str]) -> bool | None:
    return compare_type(
        MigrationContext.configure(dialect_name="postgresql"),
        Column("status", inspected_type),
        Column("status", metadata_type),
        inspected_type,
        metadata_type,
    )


def test_flags_an_enum_value_the_database_lacks() -> None:
    database = ENUM("pending", "done", name="status")
    model = Enum("pending", "done", "failed", name="status")

    assert _compare(database, model) is True


def test_leaves_a_matching_enum_to_the_default_comparison() -> None:
    database = ENUM("pending", "done", name="status")
    model = Enum("pending", "done", name="status")

    assert _compare(database, model) is None


def test_leaves_an_extra_database_value_to_the_default_comparison() -> None:
    database = ENUM("pending", "done", "archived", name="status")
    model = Enum("pending", "done", name="status")

    assert _compare(database, model) is None


def test_leaves_a_non_enum_column_to_the_default_comparison() -> None:
    assert _compare(String(), Enum("pending", "done", name="status")) is None
