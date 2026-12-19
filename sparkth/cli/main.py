import typer

from sparkth.cli import analytics, audit, groups, migrate, roles, users
from sparkth.cli.hooks import PLUGIN_CLI_APPS
from sparkth.lib.log import configure_logging
from sparkth.lib.plugins import get_plugin_loader

app = typer.Typer(help="Root command for all CLI tools")

app.add_typer(users.app, name="users")
app.add_typer(roles.app, name="roles")
app.add_typer(groups.app, name="groups")
app.add_typer(analytics.app, name="analytics")
app.add_typer(audit.app, name="audit")
app.command("migrate")(migrate.migrate_command)


def mount_plugin_apps(root: typer.Typer) -> None:
    """Add every loaded plugin's command group to ``root``, under the plugin's name."""
    get_plugin_loader()
    for plugin, plugin_app in PLUGIN_CLI_APPS.iter_items():
        root.add_typer(plugin_app, name=plugin.name)


def main() -> None:
    configure_logging()
    mount_plugin_apps(app)
    app()


if __name__ == "__main__":
    main()
