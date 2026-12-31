"""One-shot database migration command.

Applies both Alembic lineages (app and analytics) and then backfills TimescaleDB
continuous aggregates, so a single command brings any environment's databases up to
date. After the app database upgrade it replaces the permission cache token, so
permission grants a migration changed are read from the database. Used natively via
`make migrations` and inside the dev compose stack (see the "Dev deployment" section
of README.md).
"""

import asyncio

import typer
from alembic import command
from alembic.config import Config

from sparkth.lib.analytics import backfill_continuous_aggregates
from sparkth.lib.permissions import replace_permission_cache_token


def migrate_command() -> None:
    """Apply all pending migrations and backfill continuous aggregates.

    Runs `alembic upgrade head` for the app database, then for the analytics
    database, then a full refresh of every registered TimescaleDB continuous
    aggregate (idempotent; a no-op on a non-PostgreSQL analytics database).
    After the app database upgrade it replaces the permission cache token, so
    permission grants a migration changed are read from the database. A Redis
    that refuses prints a warning and does not fail the migration.
    Alembic config paths are resolved relative to the working directory, so run
    from the repository root (or /app inside the container).
    """
    typer.secho("Applying app database migrations...", fg=typer.colors.CYAN)
    command.upgrade(Config("alembic.ini"), "head")
    if not asyncio.run(replace_permission_cache_token()):
        typer.secho(
            "Permission cache token not replaced: Redis did not store it. "
            "Cached permission grants stay valid until they expire.",
            fg=typer.colors.YELLOW,
        )
    typer.secho("Applying analytics database migrations...", fg=typer.colors.CYAN)
    command.upgrade(Config("alembic_analytics.ini"), "head")

    refreshed = asyncio.run(backfill_continuous_aggregates())
    if refreshed is None:
        typer.secho(
            "Skipped aggregate backfill: analytics database is not PostgreSQL/TimescaleDB.",
            fg=typer.colors.YELLOW,
        )
    elif not refreshed:
        typer.secho("No continuous aggregates registered; nothing to backfill.", fg=typer.colors.YELLOW)
    else:
        typer.secho(f"Backfilled {len(refreshed)} aggregate(s): {', '.join(refreshed)}.", fg=typer.colors.GREEN)
