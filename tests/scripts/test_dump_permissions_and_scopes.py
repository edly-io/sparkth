import shutil
import subprocess
import sys
from collections.abc import Iterable, Mapping, Set
from pathlib import Path
from types import ModuleType

import pytest

from scripts import dump_permissions_and_scopes
from scripts.dump_permissions_and_scopes import (
    CORE_FILE,
    PLUGIN_FILE,
    get_core_permission_or_scope_names,
    get_outdated_paths,
    get_permission_and_scope_files,
    get_plugin_permission_or_scope_names,
    get_scope_parent_names,
    main,
    render_core_file,
    render_plugin_file,
    write_permission_and_scope_files,
)
from sparkth.lib.permissions import Permission
from sparkth.lib.permissions.scopes import ObjectlessPermissionScope, PermissionScope

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "dump_permissions_and_scopes.py"
PXC_FILE = Path(PLUGIN_FILE.format(plugin="pxc"))
COMPOSE_FILE = Path(PLUGIN_FILE.format(plugin="compose"))
FOO_FILE = Path(PLUGIN_FILE.format(plugin="foo"))
FILES = {CORE_FILE: "core\n", FOO_FILE: "foo\n"}
HEADER = "// Generated from the backend permission and scope registries by `make frontend.build.api`. Do not edit.\n"


def test_render_core_file_lists_the_names_sorted() -> None:
    assert render_core_file(["b.write", "a.read"], ["b", "a"], ["b", "a"]) == (
        HEADER
        + "\n"
        + "/** Every permission name that core registers. */\n"
        + "export type CorePermissionName =\n"
        + '  | "a.read"\n'
        + '  | "b.write";\n'
        + "\n"
        + "/** Every scope name that core registers. */\n"
        + "export const PERMISSION_SCOPES = [\n"
        + '  "a",\n'
        + '  "b",\n'
        + "] as const;\n"
        + "\n"
        + "/** A scope name that core registers. */\n"
        + "export type PermissionScopeName = (typeof PERMISSION_SCOPES)[number];\n"
        + "\n"
        + "/** Every scope core registers that names no object. */\n"
        + "export const OBJECTLESS_PERMISSION_SCOPES = [\n"
        + '  "a",\n'
        + '  "b",\n'
        + "] as const;\n"
        + "\n"
        + "/** A scope core registers that names no object. */\n"
        + "export type ObjectlessPermissionScopeName = (typeof OBJECTLESS_PERMISSION_SCOPES)[number];\n"
    )


def test_render_plugin_file_adds_the_plugin_entries() -> None:
    assert render_plugin_file(
        "foo", ["foo.bar.write", "foo.bar.read"], ["foo_bar"], {"foo_bar": "bar", "baz": "bar"}
    ) == (
        HEADER
        + "\n"
        + "/** Every scope name that the plugin registers. */\n"
        + "export const PERMISSION_SCOPES = [\n"
        + '  "foo_bar",\n'
        + "] as const;\n"
        + "\n"
        + "/** The scope whose object is picked first, for each scope that sits under one naming an object. */\n"
        + "export const PERMISSION_SCOPE_PARENTS = {\n"
        + '  foo_bar: "bar",\n'
        + "} as const;\n"
        + "\n"
        + 'declare module "@/lib/permissions/names" {\n'
        + "  interface PluginPermissions {\n"
        + "    foo:\n"
        + '      | "foo.bar.read"\n'
        + '      | "foo.bar.write";\n'
        + "  }\n"
        + "\n"
        + "  interface PluginScopes {\n"
        + "    foo: (typeof PERMISSION_SCOPES)[number];\n"
        + "  }\n"
        + "}\n"
    )


def test_render_plugin_file_without_scopes_lists_none() -> None:
    assert render_plugin_file("foo", ["foo.bar.read"], [], {}) == (
        HEADER
        + "\n"
        + "export {};\n"
        + "\n"
        + 'declare module "@/lib/permissions/names" {\n'
        + "  interface PluginPermissions {\n"
        + "    foo:\n"
        + '      | "foo.bar.read";\n'
        + "  }\n"
        + "}\n"
    )


def test_render_plugin_file_lists_no_parents_when_no_scope_sits_under_one_naming_an_object() -> None:
    assert "PERMISSION_SCOPE_PARENTS" not in render_plugin_file("foo", [], ["foo_bar"], {"baz": "bar"})


def test_get_permission_and_scope_files_gives_each_owner_its_file(tmp_path: Path) -> None:
    (tmp_path / "plugins" / "foo").mkdir(parents=True)

    files = get_permission_and_scope_files(
        ["a.read"], ["a"], ["a"], {"foo": ["foo.bar.read"]}, {"foo": ["foo_bar"]}, {"foo_bar": "a"}, tmp_path
    )

    assert files == {
        CORE_FILE: render_core_file(["a.read"], ["a"], ["a"]),
        Path("plugins/foo/src/permissions.ts"): render_plugin_file(
            "foo", ["foo.bar.read"], ["foo_bar"], {"foo_bar": "a"}
        ),
    }


def test_get_permission_and_scope_files_gives_a_plugin_with_only_scopes_its_file(tmp_path: Path) -> None:
    (tmp_path / "plugins" / "foo").mkdir(parents=True)

    files = get_permission_and_scope_files(["a.read"], ["a"], ["a"], {}, {"foo": ["foo_bar"]}, {}, tmp_path)

    assert files[Path("plugins/foo/src/permissions.ts")] == render_plugin_file("foo", [], ["foo_bar"], {})
    assert "interface PluginPermissions" not in files[Path("plugins/foo/src/permissions.ts")]


def test_get_permission_and_scope_files_skips_a_plugin_without_a_frontend_directory(tmp_path: Path) -> None:
    files = get_permission_and_scope_files(["a.read"], ["a"], ["a"], {"foo": ["foo.bar.read"]}, {}, {}, tmp_path)

    assert list(files) == [CORE_FILE]


def test_written_files_are_not_outdated(tmp_path: Path) -> None:
    write_permission_and_scope_files(FILES, tmp_path)

    assert (tmp_path / CORE_FILE).read_text() == "core\n"
    assert (tmp_path / FOO_FILE).read_text() == "foo\n"
    assert get_outdated_paths(FILES, tmp_path) == []


def test_a_missing_file_is_outdated(tmp_path: Path) -> None:
    assert get_outdated_paths(FILES, tmp_path) == [CORE_FILE, FOO_FILE]


def test_a_hand_edited_file_is_outdated(tmp_path: Path) -> None:
    write_permission_and_scope_files(FILES, tmp_path)
    (tmp_path / FOO_FILE).write_text("edited\n")

    assert get_outdated_paths(FILES, tmp_path) == [FOO_FILE]


def test_a_plugin_file_without_permissions_is_outdated_and_deleted_on_write(tmp_path: Path) -> None:
    write_permission_and_scope_files(FILES, tmp_path)
    only_core = {CORE_FILE: "core\n"}

    assert get_outdated_paths(only_core, tmp_path) == [FOO_FILE]

    write_permission_and_scope_files(only_core, tmp_path)

    assert not (tmp_path / FOO_FILE).exists()
    assert get_outdated_paths(only_core, tmp_path) == []


def _module(name: str, *values: Permission | PermissionScope) -> ModuleType:
    module = ModuleType(name)
    for value in values:
        setattr(module, value.name.replace(".", "_"), value)
    return module


def _by_name(*modules: ModuleType) -> Mapping[str, ModuleType]:
    return {module.__name__: module for module in modules}


def test_a_plugin_owns_a_registered_permission_that_its_module_holds() -> None:
    foo_read = Permission("foo.read")
    modules = _by_name(_module("sparkth.plugins.foo.plugin", foo_read))

    assert get_plugin_permission_or_scope_names(["sparkth.plugins.foo"], modules, {"foo.read"}, Permission) == {
        "foo": ["foo.read"]
    }


def test_a_permission_held_outside_the_plugins_package_is_not_the_plugins() -> None:
    bar_read = Permission("bar.read")
    foo_read = Permission("foo.read")
    modules = _by_name(
        _module("sparkth.core.bar", bar_read),
        _module("sparkth.plugins.foo.plugin", foo_read, bar_read),
    )

    owned = get_plugin_permission_or_scope_names(["sparkth.plugins.foo"], modules, {"bar.read", "foo.read"}, Permission)

    assert owned == {"foo": ["foo.read"]}


def test_a_permission_that_is_not_registered_is_left_out() -> None:
    modules = _by_name(_module("sparkth.plugins.foo.plugin", Permission("foo.read"), Permission("foo.write")))

    owned = get_plugin_permission_or_scope_names(["sparkth.plugins.foo"], modules, {"foo.read"}, Permission)

    assert owned == {"foo": ["foo.read"]}


def test_a_plugin_that_holds_no_permission_of_its_own_has_no_key() -> None:
    bar_read = Permission("bar.read")
    modules = _by_name(_module("sparkth.core.bar", bar_read), _module("sparkth.plugins.foo.plugin", bar_read))

    assert get_plugin_permission_or_scope_names(["sparkth.plugins.foo"], modules, {"bar.read"}, Permission) == {}


def test_a_plugin_owns_a_registered_scope_that_its_module_holds() -> None:
    bar = PermissionScope("bar")
    modules = _by_name(
        _module("sparkth.core.bar", bar),
        _module("sparkth.plugins.foo.permissions", bar, PermissionScope("foo"), Permission("foo.read")),
    )

    owned = get_plugin_permission_or_scope_names(
        ["sparkth.plugins.foo"], modules, {"bar", "foo", "foo.read"}, PermissionScope
    )

    assert owned == {"foo": ["foo"]}


def test_core_names_are_the_registered_names_no_plugin_owns_sorted() -> None:
    registered = {"foo.write", "bar.write", "foo.read", "bar.read"}

    assert get_core_permission_or_scope_names(registered, {"foo": ["foo.read", "foo.write"]}) == [
        "bar.read",
        "bar.write",
    ]


def test_scope_parent_names_leave_out_a_root_and_a_scope_under_one_naming_no_object() -> None:
    root = ObjectlessPermissionScope("root")
    bar = PermissionScope("bar", parent=root)
    foo = PermissionScope("foo", parent=bar)

    assert get_scope_parent_names([root, bar, foo]) == {"foo": "bar"}


def _get_names_with_global_as_a_plugin_scope(
    plugin_packages: Iterable[str],
    modules: Mapping[str, ModuleType],
    registered_names: Set[str],
    kind: type[Permission | PermissionScope],
) -> dict[str, list[str]]:
    return {"foo": ["global"]} if kind is PermissionScope else {}


def test_script_refuses_a_plugin_scope_that_names_no_object(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        dump_permissions_and_scopes, "get_plugin_permission_or_scope_names", _get_names_with_global_as_a_plugin_scope
    )
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), str(tmp_path)])

    with pytest.raises(SystemExit) as exit_info:
        main()

    assert exit_info.value.code == 3
    assert "global" in capsys.readouterr().err
    assert not (tmp_path / CORE_FILE).exists()


def _run_script(frontend_root: Path, *flags: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(frontend_root), *flags], capture_output=True, text=True, cwd=REPO_ROOT
    )


@pytest.fixture(scope="module")
def frontend_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A frontend tree with three plugin directories, filled by one write run of the script."""
    root = tmp_path_factory.mktemp("frontend")
    (root / "plugins" / "pxc").mkdir(parents=True)
    (root / "plugins" / "compose").mkdir()
    (root / "plugins" / "canvas").mkdir()
    result = _run_script(root)
    assert result.returncode == 0, result.stderr
    return root


def test_script_writes_each_owner_its_names(frontend_root: Path) -> None:
    core_file = (frontend_root / CORE_FILE).read_text()
    pxc_file = (frontend_root / PXC_FILE).read_text()

    # A core name, and a core name that the pxc plugin imports, both stay in the core file.
    assert '"analytics.read"' in core_file
    assert '"plugin.use"' in core_file
    assert '"plugin.use"' not in pxc_file
    assert '"pxc.activity.play"' in pxc_file
    assert '"pxc.activity.play"' not in core_file
    # canvas declares no permission, and googledrive has no directory in this tree.
    assert not (frontend_root / "plugins" / "canvas" / "src").exists()
    assert not (frontend_root / "plugins" / "googledrive").exists()


def test_script_writes_each_owner_its_scope_names(frontend_root: Path) -> None:
    core_file = (frontend_root / CORE_FILE).read_text()
    compose_file = (frontend_root / COMPOSE_FILE).read_text()

    assert '"global"' in core_file
    assert '"user"' in core_file
    assert 'export const PERMISSION_SCOPES = [\n  "conversation",\n] as const;' in compose_file
    assert 'export const PERMISSION_SCOPE_PARENTS = {\n  conversation: "user",\n} as const;' in compose_file
    assert '"conversation"' not in core_file


def test_script_lists_only_the_objectless_core_scopes_as_objectless(frontend_root: Path) -> None:
    core_file = (frontend_root / CORE_FILE).read_text()

    assert 'export const OBJECTLESS_PERMISSION_SCOPES = [\n  "global",\n  "whitelist",\n] as const;' in core_file


def test_check_passes_on_fresh_files_and_fails_on_an_edited_one(frontend_root: Path, tmp_path: Path) -> None:
    tree = tmp_path / "frontend"
    shutil.copytree(frontend_root, tree)
    assert _run_script(tree, "--check").returncode == 0

    (tree / PXC_FILE).write_text("edited\n")
    result = _run_script(tree, "--check")

    assert result.returncode == 1
    assert str(PXC_FILE) in result.stderr
    assert "make frontend.build.api" in result.stderr
    assert (tree / PXC_FILE).read_text() == "edited\n"


def test_script_refuses_a_frontend_root_that_is_not_a_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), str(tmp_path / "missing")])

    with pytest.raises(SystemExit) as exit_info:
        main()

    assert exit_info.value.code == 2
    assert not (tmp_path / "missing").exists()
