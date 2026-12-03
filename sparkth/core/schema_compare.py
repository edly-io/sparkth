"""Type comparison hook for Alembic autogenerate, which compares PostgreSQL enums by name alone."""

from typing import Any

from alembic.runtime.migration import MigrationContext
from sqlalchemy import Column, Enum
from sqlalchemy.types import TypeEngine


def compare_type(
    migration_context: MigrationContext,
    inspected_column: Column[Any],
    metadata_column: Column[Any],
    inspected_type: TypeEngine[Any],
    metadata_type: TypeEngine[Any],
) -> bool | None:
    """Report a type change when the database's enum lacks a value the model's enum declares.

    Every other column is left to the default comparison.

    Args:
        migration_context: The running migration context.
        inspected_column: The column as reflected from the database.
        metadata_column: The column as the model declares it.
        inspected_type: The reflected column's type.
        metadata_type: The declared column's type.

    Returns:
        True when the database enum is missing a declared value, otherwise None for the default comparison.
    """
    if (
        isinstance(inspected_type, Enum)
        and isinstance(metadata_type, Enum)
        and not set(metadata_type.enums).issubset(inspected_type.enums)
    ):
        return True
    return None
