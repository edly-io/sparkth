"""Write the frontend permission and scope name files from the backend permission and scope registries.

Core gets one file listing its permission and scope names and the scopes that name no object. Each plugin that has a
frontend directory gets one that lists its scopes and their parents, and adds its own names to the shared plugin
interfaces.
"""

import argparse
import sys
from collections.abc import Iterable, Mapping, Set
from itertools import chain
from pathlib import Path
from types import ModuleType

from sparkth.lib.permissions import Permission
from sparkth.lib.permissions.hooks import PERMISSION_SCOPES, PERMISSIONS
from sparkth.lib.permissions.scopes import ObjectlessPermissionScope, PermissionScope
from sparkth.lib.plugins import get_plugin_loader
from sparkth.main import assemble_app

REGENERATE_COMMAND = "make frontend.build.api"
"""The command that regenerates the permission and scope name files."""

HEADER = f"// Generated from the backend permission and scope registries by `{REGENERATE_COMMAND}`. Do not edit.\n"
"""First line of every generated file."""

CORE_FILE = Path("core/permissions/permissions.ts")
"""Where the core permission and scope names go, relative to the frontend root."""

PLUGIN_FILE = "plugins/{plugin}/src/permissions.ts"
"""Where a plugin's permission and scope names go, relative to the frontend root. Fill in its directory name."""

PLUGINS_PACKAGE = "sparkth.plugins"
"""The package that holds the built-in plugins."""


def render_union_members(names: Iterable[str], indent: str) -> str:
    """Render permission or scope names as the members of a TypeScript string union, sorted, one per line.

    Args:
        names: The permission or scope names to list.
        indent: The whitespace that starts each line.

    Returns:
        The union members, with the last one ending in a semicolon.
    """
    return "\n".join(f'{indent}| "{name}"' for name in sorted(names)) + ";\n"


def render_array_members(names: Iterable[str]) -> str:
    """Render scope names as the items of a TypeScript array, sorted, one per line.

    Args:
        names: The scope names to list.

    Returns:
        The array items, each ending in a comma.
    """
    return "".join(f'  "{name}",\n' for name in sorted(names))


def render_core_file(
    permission_names: Iterable[str], scope_names: Iterable[str], objectless_scope_names: Iterable[str]
) -> str:
    """Render the file that lists the permission and scope names core registers.

    The scopes are listed as values, so the frontend can go through them and tell the ones that name no object apart
    while it runs.

    Args:
        permission_names: The permission names core registers.
        scope_names: The scope names core registers.
        objectless_scope_names: The scope names core registers that name no object.

    Returns:
        The file's text.
    """
    return (
        HEADER
        + "\n"
        + "/** Every permission name that core registers. */\n"
        + "export type CorePermissionName =\n"
        + render_union_members(permission_names, "  ")
        + "\n"
        + "/** Every scope name that core registers. */\n"
        + "export const PERMISSION_SCOPES = [\n"
        + render_array_members(scope_names)
        + "] as const;\n"
        + "\n"
        + "/** A scope name that core registers. */\n"
        + "export type PermissionScopeName = (typeof PERMISSION_SCOPES)[number];\n"
        + "\n"
        + "/** Every scope core registers that names no object. */\n"
        + "export const OBJECTLESS_PERMISSION_SCOPES = [\n"
        + render_array_members(objectless_scope_names)
        + "] as const;\n"
        + "\n"
        + "/** A scope core registers that names no object. */\n"
        + "export type ObjectlessPermissionScopeName = (typeof OBJECTLESS_PERMISSION_SCOPES)[number];\n"
    )


def render_plugin_interface(interface: str, plugin: str, names: Iterable[str]) -> str:
    """Render one shared plugin interface with the plugin's entry in it.

    Args:
        interface: The interface's name.
        plugin: The plugin's directory name, used as the entry key.
        names: The permission or scope names the entry holds.

    Returns:
        The interface's text, indented to sit inside the module declaration.
    """
    return f"  interface {interface} {{\n    {plugin}:\n" + render_union_members(names, "      ") + "  }\n"


def render_scope_parents(scope_names: Iterable[str], scope_parent_names: Mapping[str, str]) -> str:
    """Render the parent of each scope that sits under a scope naming an object, as a TypeScript object.

    Args:
        scope_names: The scope names to look up.
        scope_parent_names: The parent's name of each scope that sits under a scope naming an object.

    Returns:
        The object's declaration, or an empty string when none of the scopes has such a parent.
    """
    parents = "".join(
        f'  {name}: "{scope_parent_names[name]}",\n' for name in sorted(scope_names) if name in scope_parent_names
    )
    if not parents:
        return ""

    return (
        "\n"
        + "/** The scope whose object is picked first, for each scope that sits under one naming an object. */\n"
        + "export const PERMISSION_SCOPE_PARENTS = {\n"
        + parents
        + "} as const;\n"
    )


def render_plugin_file(
    plugin: str, permission_names: Iterable[str], scope_names: Iterable[str], scope_parent_names: Mapping[str, str]
) -> str:
    """Render the file that lists a plugin's scopes and adds its names to the shared plugin interfaces.

    The scope list, the parents and an interface the plugin has no names for are left out.

    Args:
        plugin: The plugin's directory name, used as the interface key.
        permission_names: The permission names the plugin registers.
        scope_names: The scope names the plugin registers.
        scope_parent_names: The parent's name of each scope that sits under a scope naming an object.

    Returns:
        The file's text.
    """
    interfaces = []
    if permission_names:
        interfaces.append(render_plugin_interface("PluginPermissions", plugin, permission_names))
    scope_list = "export {};\n"
    if scope_names:
        interfaces.append(f"  interface PluginScopes {{\n    {plugin}: (typeof PERMISSION_SCOPES)[number];\n  }}\n")
        scope_list = (
            "/** Every scope name that the plugin registers. */\n"
            + "export const PERMISSION_SCOPES = [\n"
            + render_array_members(scope_names)
            + "] as const;\n"
            + render_scope_parents(scope_names, scope_parent_names)
        )
    return (
        HEADER
        + "\n"
        + scope_list
        + "\n"
        + 'declare module "@/lib/permissions/names" {\n'
        + "\n".join(interfaces)
        + "}\n"
    )


def get_permission_and_scope_files(
    core_permission_names: Iterable[str],
    core_scope_names: Iterable[str],
    core_objectless_scope_names: Iterable[str],
    plugin_permission_names: dict[str, list[str]],
    plugin_scope_names: dict[str, list[str]],
    scope_parent_names: Mapping[str, str],
    frontend_root: Path,
) -> dict[Path, str]:
    """Get the text of every permission and scope name file, keyed by its path under the frontend root.

    A plugin without a directory under the frontend root's `plugins` folder gets no file.

    Args:
        core_permission_names: The permission names core registers.
        core_scope_names: The scope names core registers.
        core_objectless_scope_names: The scope names core registers that name no object.
        plugin_permission_names: The permission names each plugin registers, keyed by the plugin's directory name.
        plugin_scope_names: The scope names each plugin registers, keyed by the plugin's directory name.
        scope_parent_names: The parent's name of each scope that sits under a scope naming an object.
        frontend_root: The frontend directory, used to tell which plugins have a frontend.

    Returns:
        The file text for core and for each plugin that has a frontend, keyed by path relative to the frontend root.
    """
    files = {CORE_FILE: render_core_file(core_permission_names, core_scope_names, core_objectless_scope_names)}
    for plugin in plugin_permission_names.keys() | plugin_scope_names.keys():
        if (frontend_root / "plugins" / plugin).is_dir():
            files[Path(PLUGIN_FILE.format(plugin=plugin))] = render_plugin_file(
                plugin,
                plugin_permission_names.get(plugin, []),
                plugin_scope_names.get(plugin, []),
                scope_parent_names,
            )

    return files


def get_stale_paths(files: dict[Path, str], frontend_root: Path) -> list[Path]:
    """List the plugin permission and scope name files on disk that the built files do not hold.

    Args:
        files: The text of every permission and scope name file that should exist, keyed by path relative to the
            frontend root.
        frontend_root: The frontend directory to look in.

    Returns:
        The stale paths relative to the frontend root, sorted.
    """
    on_disk = (path.relative_to(frontend_root) for path in frontend_root.glob(PLUGIN_FILE.format(plugin="*")))
    return sorted(path for path in on_disk if path not in files)


def get_outdated_paths(files: dict[Path, str], frontend_root: Path) -> list[Path]:
    """List the paths whose file on disk is missing, holds other content, or should not exist.

    Args:
        files: The text of every permission and scope name file that should exist, keyed by path relative to the
            frontend root.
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


def write_permission_and_scope_files(files: dict[Path, str], frontend_root: Path) -> None:
    """Write every permission and scope name file and delete the plugin ones that no longer belong.

    Args:
        files: The text of every permission and scope name file that should exist, keyed by path relative to the
            frontend root.
        frontend_root: The frontend directory to write into.
    """
    for path in get_stale_paths(files, frontend_root):
        (frontend_root / path).unlink()
    for path, text in files.items():
        file = frontend_root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)


def get_permission_or_scope_names_in(
    modules: Iterable[ModuleType], kind: type[Permission | PermissionScope]
) -> set[str]:
    """Collect the names of the permissions or scopes that the modules hold at module level.

    Args:
        modules: The modules to look through.
        kind: The class whose instances to collect.

    Returns:
        The permission or scope names, from any module attribute that is an instance of the class.
    """
    return {value.name for module in modules for value in vars(module).values() if isinstance(value, kind)}


def get_plugin_permission_or_scope_names(
    plugin_packages: Iterable[str],
    modules: Mapping[str, ModuleType],
    registered_names: Set[str],
    kind: type[Permission | PermissionScope],
) -> dict[str, list[str]]:
    """Find which registered permissions or scopes each plugin owns.

    A plugin owns a registered permission or scope when a module of its package holds it and no module outside the
    plugins package does, so a core permission or scope that a plugin imports stays with core, and one that was built
    but never registered is left out.

    Args:
        plugin_packages: The dotted package name of each loaded plugin, such as `sparkth.plugins.foo`.
        modules: The loaded modules to look through, keyed by dotted module name.
        registered_names: The permission or scope names in the registry.
        kind: The class whose instances the registry holds.

    Returns:
        The sorted permission or scope names keyed by the last part of the plugin's package name. A plugin with none
        has no key.
    """
    held_outside_plugins = get_permission_or_scope_names_in(
        (module for name, module in modules.items() if not name.startswith(f"{PLUGINS_PACKAGE}.")), kind
    )
    plugin_permission_or_scope_names: dict[str, list[str]] = {}
    for package in plugin_packages:
        held = get_permission_or_scope_names_in(
            (module for name, module in modules.items() if name == package or name.startswith(f"{package}.")), kind
        )
        owned = (registered_names & held) - held_outside_plugins
        if owned:
            plugin_permission_or_scope_names[package.rpartition(".")[2]] = sorted(owned)

    return plugin_permission_or_scope_names


def get_scope_parent_names(scopes: Iterable[PermissionScope]) -> dict[str, str]:
    """Get the parent's name of each scope that sits under a scope naming an object.

    Args:
        scopes: The scopes to look through.

    Returns:
        The parent's name keyed by the scope's name. A root, and a scope whose parent names no object, are left out.
    """
    return {
        scope.name: scope.parent.name
        for scope in scopes
        if scope.parent is not None and not isinstance(scope.parent, ObjectlessPermissionScope)
    }


def get_core_permission_or_scope_names(
    registered_names: Set[str], plugin_permission_or_scope_names: dict[str, list[str]]
) -> list[str]:
    """List the registered permission or scope names that no plugin owns.

    Args:
        registered_names: The permission or scope names in the registry.
        plugin_permission_or_scope_names: The permission or scope names each plugin owns, keyed by the plugin's
            directory name.

    Returns:
        The remaining registered permission or scope names, sorted.
    """
    owned_by_plugins = {name for names in plugin_permission_or_scope_names.values() for name in names}
    return sorted(registered_names - owned_by_plugins)


def main() -> None:
    """Write the permission and scope name files under a frontend root, or with `--check` report the outdated ones.

    Exits 1 when `--check` finds outdated files, 2 when the frontend root is not a directory, and 3 when a plugin
    registers a scope that names no object, which a plugin's file cannot say.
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
    registered_permission_names = {permission.name for permission in PERMISSIONS.iter_values()}
    registered_scope_names = {scope.name for scope in PERMISSION_SCOPES.iter_values()}
    plugin_permission_names = get_plugin_permission_or_scope_names(
        plugin_packages, modules, registered_permission_names, Permission
    )
    plugin_scope_names = get_plugin_permission_or_scope_names(
        plugin_packages, modules, registered_scope_names, PermissionScope
    )
    core_permission_names = get_core_permission_or_scope_names(registered_permission_names, plugin_permission_names)
    core_scope_names = get_core_permission_or_scope_names(registered_scope_names, plugin_scope_names)
    objectless_scope_names = {
        scope.name for scope in PERMISSION_SCOPES.iter_values() if isinstance(scope, ObjectlessPermissionScope)
    }
    plugin_objectless_scope_names = sorted(
        objectless_scope_names.intersection(chain.from_iterable(plugin_scope_names.values()))
    )
    if plugin_objectless_scope_names:
        parser.exit(3, f"A plugin scope must name an object: {', '.join(plugin_objectless_scope_names)}\n")
    core_objectless_scope_names = sorted(objectless_scope_names.intersection(core_scope_names))
    files = get_permission_and_scope_files(
        core_permission_names,
        core_scope_names,
        core_objectless_scope_names,
        plugin_permission_names,
        plugin_scope_names,
        get_scope_parent_names(PERMISSION_SCOPES.iter_values()),
        args.frontend_root,
    )
    if not args.check:
        write_permission_and_scope_files(files, args.frontend_root)
        return

    outdated = get_outdated_paths(files, args.frontend_root)
    if outdated:
        print(*outdated, sep="\n", file=sys.stderr)
        print(f"Run `{REGENERATE_COMMAND}` to regenerate.", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
