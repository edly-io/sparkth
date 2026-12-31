from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool
from sqlmodel import SQLModel

# Imported so SQLModel.metadata carries the saved views and audit tables for autogenerate.
from sparkth.core.analytics.explore.models import AnalyticsView  # noqa: F401
from sparkth.core.audit.models import AuditEvent  # noqa: F401
from sparkth.core.config import get_settings
from sparkth.core.models import *  # noqa: F403

# Imported so SQLModel.metadata carries the permission tables for autogenerate.
from sparkth.core.permissions.models import (  # noqa: F401
    Role,
    RoleAssignment,
    RolePermission,
)
from sparkth.core.schema_compare import compare_type
from sparkth.lib.plugins import get_plugin_loader

settings = get_settings()

config = context.config
db_url = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
config.set_main_option("sqlalchemy.url", db_url)


# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Set up the loggers named in the config file. The loggers that already exist stay on, so an error
# logged after the migrations is not lost.
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

# add your model's MetaData object here
# for 'autogenerate' support
# from myapp import mymodel
# target_metadata = mymodel.Base.metadata
target_metadata = SQLModel.metadata

# other values from the config, defined by the needs of env.py,
# can be acquired:
# my_important_option = config.get_main_option("my_important_option")
# ... etc.


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    # Load plugin models before running migrations
    get_plugin_loader()

    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode.

    In this scenario we need to create an Engine
    and associate a connection with the context.

    """
    # Load plugin models before running migrations
    get_plugin_loader()

    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, compare_type=compare_type)

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
