"""Write the frontend permission name files from the backend permission registry.

Core gets one declaration file listing its permission names, and each plugin that has a frontend directory gets one
that adds its own names to the shared plugin interface.
"""

import argparse
import sys
from collections.abc import Iterable, Mapping, Set
from pathlib import Path
from types import ModuleType

from sparkth.lib.permissions import Permission
from sparkth.lib.permissions.hooks import PERMISSIONS
from sparkth.lib.plugins import get_plugin_loader
from sparkth.main import assemble_app

REGENERATE_COMMAND = "make frontend.build.api"
"""The command that regenerates the permission name files."""

HEADER = f"// Generated from the backend permission registry by `{REGENERATE_COMMAND}`. Do not edit.\n"
"""First line of every generated file."""

CORE_FILE = Path("core/permissions/permissions.d.ts")
"""Where the core permission names go, relative to the frontend root."""

PLUGIN_FILE = "plugins/{plugin}/src/permissions.d.ts"
"""Where a plugin's permission names go, relative to the frontend root. Fill in the plugin's directory name."""

PLUGINS_PACKAGE = "sparkth.plugins"
"""The package that holds the built-in plugins."""


def render_union_members(names: Iterable[str], indent: str) -> str:
    """Render permission names as the members of a TypeScript string union, sorted, one per line.

    Args:
        names: The permission names to list.
        indent: The whitespace that starts each line.

    Returns:
        The union members, with the last one ending in a semicolon.
    """
    return "\n".join(f'{indent}| "{name}"' for name in sorted(names)) + ";\n"


def render_core_file(names: Iterable[str]) -> str:
    """Render the declaration file that lists the permission names core registers.

    Args:
        names: The permission names core registers.

    Returns:
        The file's text.
    """
    return (
        HEADER
        + "\n"
        + "/** Every permission name that core registers. */\n"
        + "export type CorePermissionName =\n"
        + render_union_members(names, "  ")
    )


def render_plugin_file(plugin: str, names: Iterable[str]) -> str:
    """Render the declaration file that adds a plugin's permission names to the shared plugin interface.

    Args:
        plugin: The plugin's directory name, used as the interface key.
        names: The permission names the plugin registers.

    Returns:
        The file's text.
    """
    return (
        HEADER
        + "\n"
        + "export {};\n"
        + "\n"
        + 'declare module "@/lib/permissions/names" {\n'
        + "  interface PluginPermissions {\n"
        + f"    {plugin}:\n"
        + render_union_members(names, "      ")
        + "  }\n"
        + "}\n"
    )


def build_permission_files(
    core_names: Iterable[str],
    plugin_permission_names: dict[str, list[str]],
    frontend_root: Path,
) -> dict[Path, str]:
    """Build the text of every permission name file, keyed by its path under the frontend root.

    A plugin without a directory under the frontend root's `plugins` folder gets no file.

    Args:
        core_names: The permission names core registers.
        plugin_permission_names: The permission names each plugin registers, keyed by the plugin's directory name.
        frontend_root: The frontend directory, used to tell which plugins have a frontend.

    Returns:
        The file text for core and for each plugin that has a frontend, keyed by path relative to the frontend root.
    """
    files = {CORE_FILE: render_core_file(core_names)}
    for plugin, names in plugin_permission_names.items():
        if (frontend_root / "plugins" / plugin).is_dir():
            files[Path(PLUGIN_FILE.format(plugin=plugin))] = render_plugin_file(plugin, names)

    return files


def get_stale_paths(files: dict[Path, str], frontend_root: Path) -> list[Path]:
    """List the plugin permission name files on disk that the built files do not hold.

    Args:
        files: The text of every permission name file that should exist, keyed by path relative to the frontend root.
        frontend_root: The frontend directory to look in.

    Returns:
        The stale paths relative to the frontend root, sorted.
    """
    on_disk = (path.relative_to(frontend_root) for path in frontend_root.glob(PLUGIN_FILE.format(plugin="*")))
    return sorted(path for path in on_disk if path not in files)


def get_outdated_paths(files: dict[Path, str], frontend_root: Path) -> list[Path]:
    """List the paths whose file on disk is missing, holds other content, or should not exist.

    Args:
        files: The text of every permission name file that should exist, keyed by path relative to the frontend root.
        frontend_root: The frontend directory to compare against.

    Returns:
        The outdated paths relative to the frontend root, sorted.
    """
    changed = []
    for path, text in files.items():
        file = frontend_root / path
        if not file.is_file() or file.read_text() != text:
            changed.append(path)

    return sorted(changed + get_stale_paths(files, frontend_root))


def write_permission_files(files: dict[Path, str], frontend_root: Path) -> None:
    """Write every permission name file and delete the plugin ones that no longer belong.

    Args:
        files: The text of every permission name file that should exist, keyed by path relative to the frontend root.
        frontend_root: The frontend directory to write into.
    """
    for path in get_stale_paths(files, frontend_root):
        (frontend_root / path).unlink()
    for path, text in files.items():
        file = frontend_root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)


def get_permission_names_in(modules: Iterable[ModuleType]) -> set[str]:
    """Collect the names of the permissions that the modules hold at module level.

    Args:
        modules: The modules to look through.

    Returns:
        The permission names, from any module attribute that is a permission.
    """
    return {value.name for module in modules for value in vars(module).values() if isinstance(value, Permission)}


def get_plugin_permission_names(
    plugin_packages: Iterable[str], modules: Mapping[str, ModuleType], registered_names: Set[str]
) -> dict[str, list[str]]:
    """Find which registered permissions each plugin owns.

    A plugin owns a registered permission when a module of its package holds it and no module outside the plugins
    package does, so a core permission that a plugin imports stays with core, and a permission that was built but
    never registered is left out.

    Args:
        plugin_packages: The dotted package name of each loaded plugin, such as `sparkth.plugins.foo`.
        modules: The loaded modules to look through, keyed by dotted module name.
        registered_names: The names in the permission registry.

    Returns:
        The sorted permission names keyed by the last part of the plugin's package name. A plugin with none has no key.
    """
    held_outside_plugins = get_permission_names_in(
        module for name, module in modules.items() if not name.startswith(f"{PLUGINS_PACKAGE}.")
    )
    plugin_permission_names: dict[str, list[str]] = {}
    for package in plugin_packages:
        held = get_permission_names_in(
            module for name, module in modules.items() if name == package or name.startswith(f"{package}.")
        )
        owned = (registered_names & held) - held_outside_plugins
        if owned:
            plugin_permission_names[package.rpartition(".")[2]] = sorted(owned)

    return plugin_permission_names


def get_core_permission_names(registered_names: Set[str], plugin_permission_names: dict[str, list[str]]) -> list[str]:
    """List the registered permission names that no plugin owns.

    Args:
        registered_names: The names in the permission registry.
        plugin_permission_names: The permission names each plugin owns, keyed by the plugin's directory name.

    Returns:
        The remaining registered names, sorted.
    """
    plugin_names = {name for names in plugin_permission_names.values() for name in names}
    return sorted(registered_names - plugin_names)


def main() -> None:
    """Write the permission name files under a frontend root, or with `--check` report the outdated ones.

    Exits 1 when `--check` finds outdated files, and 2 when the frontend root is not a directory.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("frontend_root", type=Path, help="The frontend directory to write into.")
    parser.add_argument("--check", action="store_true", help="Write nothing and exit 1 if any file is outdated.")
    args = parser.parse_args()
    if not args.frontend_root.is_dir():
        parser.error(f"{args.frontend_root} is not a directory")

    assemble_app()
    modules = {name: module for name, module in sys.modules.items() if name.startswith("sparkth.")}
    plugin_packages = [
        type(plugin).__module__.rpartition(".")[0] for _name, plugin in get_plugin_loader().get_loaded_plugins()
    ]
    registered_names = {permission.name for permission in PERMISSIONS.iter_values()}
    plugin_permission_names = get_plugin_permission_names(plugin_packages, modules, registered_names)
    core_names = get_core_permission_names(registered_names, plugin_permission_names)
    files = build_permission_files(core_names, plugin_permission_names, args.frontend_root)
    if not args.check:
        write_permission_files(files, args.frontend_root)
        return

    outdated = get_outdated_paths(files, args.frontend_root)
    if outdated:
        print(*outdated, sep="\n", file=sys.stderr)
        print(f"Run `{REGENERATE_COMMAND}` to regenerate.", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
