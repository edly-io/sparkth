---
name: sparkth-database-migrations
description: Use when creating, applying, and troubleshooting Alembic migrations in Sparkth. Meant for both lineages (app and analytics), autogenerate mechanics and resolving split heads.
---

# Database Migrations

**Never edit an existing migration file. No exceptions.** Any schema change — add column, drop
column, rename, alter type, add index — requires a new migration file. Editing one that has already
been applied breaks those environments, causing irreproducible state across dev, staging, and
production.

## Creating a migration

```bash
alembic revision --autogenerate -m "describe your change"
```

**Never hand-craft migration filenames or revision IDs.** Always use
`alembic revision --autogenerate` — it generates a valid random hex revision ID. Hand-crafted IDs
risk tooling confusion and non-hex characters that break Alembic expectations.

**Autogenerate cannot add a value to a PostgreSQL enum.** For a value added to a model's enum it
proposes an `alter_column` that adds nothing. Replace that op with
`op.execute("ALTER TYPE <type_name> ADD VALUE IF NOT EXISTS '<value>'")`.

## Applying migrations

```bash
make migrations
```

It runs the `sparkth migrate` CLI command (`sparkth/cli/migrate.py`), which upgrades the app
database, replaces the permission cache token, upgrades the analytics database and then backfills
continuous aggregates, in that order. The new token makes permission grants that a migration changed
be read from the database. If Redis refuses the new token, the command prints a warning and carries
on without failing, and cached permission grants stay valid until they expire.

## Two independent lineages

The project has two Alembic lineages:

| Lineage               | Config                  | Migrations directory            | Metadata                                           |
|-----------------------|-------------------------|---------------------------------|----------------------------------------------------|
| Application database  | `alembic.ini`           | `sparkth/migrations/app/`       | `SQLModel.metadata`                                |
| Analytics database    | `alembic_analytics.ini` | `sparkth/migrations/analytics/` | `sparkth.core.analytics.models.analytics_metadata` |

`make migrations` applies both. Generate an analytics migration with:

```bash
alembic -c alembic_analytics.ini revision --autogenerate -m "..."
```

The two databases never share metadata.

## Continuous aggregates need a backfill after migrating

A TimescaleDB continuous aggregate is created `WITH NO DATA` — creating it with data would backfill
inside Alembic's transaction. Its refresh policy only covers a trailing window, so once the first
policy run advances the materialization watermark, buckets older than that window vanish from the
view and pre-migration history is lost.

The backfill full-refreshes every registered aggregate (`refresh_continuous_aggregate` over the
whole range); it is idempotent and a no-op on SQLite. The `migrate` CLI command (and therefore
`make migrations` and the production migration step in the README) runs it automatically after
applying migrations. To refresh a single aggregate by name, use:

```bash
make analytics-backfill
```

## Preventing split heads

Multiple Alembic heads occur when two branches each generate a migration from the same parent
revision and merge independently. Before creating a new migration, always check for existing heads:

```bash
alembic heads
```

If there are already multiple heads, merge them first:

```bash
alembic merge heads -m "merge migration heads"
```

After merging a PR that adds a migration, any other in-flight branch that also adds a migration
must rebase so its `down_revision` points to the new tip — otherwise merging it will create another
split head.

## Schema drift lane

The SQLite suite builds its schema from the models, so it cannot see a model that disagrees
with the migrations on PostgreSQL, such as a native enum over a `varchar` column, or an enum value the database
type lacks. `make test.backend.schema-drift` migrates two fresh scratch databases, `sparkth_schema_check` and
`sparkth_analytics_schema_check`, on the running compose `db` service and runs `alembic check` on each lineage.
Start the service with `make services.up` first: the target never starts containers. The scratch databases stay
after a run for inspection, and the next run replaces them. A failure means a model change has no matching
migration, or a migration does not match its model: add a new migration. In CI the lane runs in the
`schema-drift` job on every non-draft PR.
