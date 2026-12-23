"""Tests for the one-shot `migrate` CLI command (sparkth.cli.migrate).

The command orchestrates Alembic and the continuous-aggregate backfill; the test
asserts the orchestration (both lineages upgraded, the permission cache token replaced
between them, then the backfill) rather than running real migrations, which need
dialect-specific DDL.
"""

from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from alembic import command
from alembic.config import Config
from redis.exceptions import ConnectionError as RedisConnectionError

from sparkth.cli import migrate
from sparkth.lib.testing import FakeRedis

TOKEN_KEY = "permissions:permission_cache_token"


async def _backfill_nothing(name: str | None = None) -> None:
    return None


def test_migrate_upgrades_both_lineages_then_backfills(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, ...]] = []

    def fake_upgrade(config: Config, revision: str) -> None:
        assert config.config_file_name is not None
        calls.append(("upgrade", Path(config.config_file_name).name, revision))

    async def fake_backfill(name: str | None = None) -> list[str]:
        calls.append(("backfill", str(name)))
        return ["course_activity_daily"]

    monkeypatch.setattr(command, "upgrade", fake_upgrade)
    monkeypatch.setattr(migrate, "backfill_continuous_aggregates", fake_backfill)

    migrate.migrate_command()

    assert calls == [
        ("upgrade", "alembic.ini", "head"),
        ("upgrade", "alembic_analytics.ini", "head"),
        ("backfill", "None"),
    ]


def test_migrate_reports_skipped_backfill_on_non_postgres(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(command, "upgrade", lambda config, revision: None)

    async def fake_backfill(name: str | None = None) -> None:
        return None

    monkeypatch.setattr(migrate, "backfill_continuous_aggregates", fake_backfill)

    migrate.migrate_command()

    assert "Skipped" in capsys.readouterr().out


def test_migrate_replaces_the_permission_cache_token_between_the_two_upgrades(
    monkeypatch: pytest.MonkeyPatch, fake_redis: FakeRedis
) -> None:
    fake_redis.store[TOKEN_KEY] = "0" * 32
    tokens_at_upgrade: list[str] = []
    monkeypatch.setattr(
        command, "upgrade", lambda config, revision: tokens_at_upgrade.append(fake_redis.store[TOKEN_KEY])
    )
    monkeypatch.setattr(migrate, "backfill_continuous_aggregates", _backfill_nothing)

    migrate.migrate_command()

    assert tokens_at_upgrade[0] == "0" * 32
    assert tokens_at_upgrade[1] != "0" * 32


def test_migrate_succeeds_and_warns_when_redis_refuses_the_token(
    monkeypatch: pytest.MonkeyPatch, fake_redis: FakeRedis, capsys: pytest.CaptureFixture[str]
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(fake_redis, "set", AsyncMock(side_effect=RedisConnectionError("Connection refused")))
    monkeypatch.setattr(command, "upgrade", lambda config, revision: calls.append("upgrade"))
    monkeypatch.setattr(migrate, "backfill_continuous_aggregates", _backfill_nothing)

    migrate.migrate_command()

    assert calls == ["upgrade", "upgrade"]
    assert "Permission cache token not replaced" in capsys.readouterr().out
