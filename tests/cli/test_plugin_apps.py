"""Tests for mounting the command groups plugins contribute onto the CLI."""

from collections.abc import Generator

import pytest
import typer
from typer.testing import CliRunner

from sparkth.cli.hooks import PLUGIN_CLI_APPS
from sparkth.cli.main import mount_plugin_apps
from sparkth.lib.plugins import SparkthPlugin

greeter = typer.Typer()


@greeter.callback()
def _greeter() -> None:
    """Greeting commands."""


@greeter.command("hello")
def _hello() -> None:
    typer.echo("hello from the plugin")


@pytest.fixture
def greeter_plugin() -> Generator[SparkthPlugin]:
    """A plugin named ``greeter`` that contributes the group above; the hook is restored afterwards."""
    registered = dict(PLUGIN_CLI_APPS._items)
    plugin = SparkthPlugin("greeter")
    PLUGIN_CLI_APPS.add_item(plugin, greeter)
    yield plugin
    PLUGIN_CLI_APPS._items.clear()
    PLUGIN_CLI_APPS._items.update(registered)


@pytest.mark.usefixtures("greeter_plugin")
def test_a_plugin_command_runs_under_the_plugin_name() -> None:
    root = typer.Typer()

    mount_plugin_apps(root)
    result = CliRunner().invoke(root, ["greeter", "hello"])

    assert result.exit_code == 0
    assert "hello from the plugin" in result.output


def test_the_open_edx_plugin_contributes_its_site_command() -> None:
    root = typer.Typer()

    mount_plugin_apps(root)
    result = CliRunner().invoke(root, ["openedx", "register-site", "--help"])

    assert result.exit_code == 0
    assert "JSON file" in result.output
