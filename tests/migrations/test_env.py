"""Tests for the Alembic environment files of the app and analytics databases."""

import logging
from collections.abc import Generator
from io import StringIO

import pytest
from alembic.config import Config
from alembic.runtime.environment import EnvironmentContext
from alembic.script import ScriptDirectory

from sparkth.lib.permissions import replace_permission_cache_token


@pytest.fixture
def restore_logging() -> Generator[None]:
    """Put the process-wide logging setup back after a test that loads another one."""
    root = logging.getLogger()
    root_handlers = root.handlers[:]
    loggers = [root, *(item for item in root.manager.loggerDict.values() if isinstance(item, logging.Logger))]
    states = [(logger, logger.level, logger.disabled) for logger in loggers]
    yield
    root.handlers[:] = root_handlers
    for logger, level, disabled in states:
        logger.setLevel(level)
        logger.disabled = disabled


@pytest.mark.parametrize("config_file", ["alembic.ini", "alembic_analytics.ini"])
@pytest.mark.usefixtures("restore_logging", "refuse_redis_writes")
async def test_a_refused_token_is_logged_after_the_environment_ran(
    config_file: str, capsys: pytest.CaptureFixture[str]
) -> None:
    config = Config(config_file, output_buffer=StringIO())
    script = ScriptDirectory.from_config(config)
    # Offline mode with no revision to run: the environment file runs in full and opens no database.
    with EnvironmentContext(config, script, fn=lambda revision, migration_context: [], as_sql=True):
        script.run_env()

    await replace_permission_cache_token()

    logged = capsys.readouterr().err
    assert "Connection refused" in logged
    assert "Permission cache token not replaced" in logged
