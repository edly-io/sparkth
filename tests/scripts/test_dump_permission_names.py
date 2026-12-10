import shutil
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from types import ModuleType

import pytest

from scripts.dump_permission_names import (
    CORE_FILE,
    PLUGIN_FILE,
    build_permission_files,
    get_core_permission_names,
    get_outdated_paths,
    get_plugin_permission_names,
    main,
    render_core_file,
    render_plugin_file,
    write_permission_files,
)
from sparkth.lib.permissions import Permission

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "dump_permission_names.py"
PXC_FILE = Path(PLUGIN_FILE.format(plugin="pxc"))
FOO_FILE = Path(PLUGIN_FILE.format(plugin="foo"))
FILES = {CORE_FILE: "core\n", FOO_FILE: "foo\n"}
HEADER = "// Generated from the backend permission registry by `make frontend.build.api`. Do not edit.\n"


def test_render_core_file_lists_the_names_sorted() -> None:
    assert render_core_file(["b.write", "a.read"]) == (
        HEADER
        + "\n"
        + "/** Every permission name that core registers. */\n"
        + "export type CorePermissionName =\n"
        + '  | "a.read"\n'
        + '  | "b.write";\n'
    )


def test_render_plugin_file_adds_the_plugin_entry() -> None:
    assert render_plugin_file("foo", ["foo.bar.write", "foo.bar.read"]) == (
        HEADER
        + "\n"
        + "export {};\n"
        + "\n"
        + 'declare module "@/lib/permissions/names" {\n'
        + "  interface PluginPermissions {\n"
        + "    foo:\n"
        + '      | "foo.bar.read"\n'
        + '      | "foo.bar.write";\n'
        + "  }\n"
        + "}\n"
    )


def test_build_permission_files_gives_each_owner_its_file(tmp_path: Path) -> None:
    (tmp_path / "plugins" / "foo").mkdir(parents=True)

    files = build_permission_files(["a.read"], {"foo": ["foo.bar.read"]}, tmp_path)

    assert files == {
        CORE_FILE: render_core_file(["a.read"]),
        Path("plugins/foo/src/permissions.d.ts"): render_plugin_file("foo", ["foo.bar.read"]),
    }


def test_build_permission_files_skips_a_plugin_without_a_frontend_directory(tmp_path: Path) -> None:
    files = build_permission_files(["a.read"], {"foo": ["foo.bar.read"]}, tmp_path)

    assert list(files) == [CORE_FILE]


def test_written_files_are_not_outdated(tmp_path: Path) -> None:
    write_permission_files(FILES, tmp_path)

    assert (tmp_path / CORE_FILE).read_text() == "core\n"
    assert (tmp_path / FOO_FILE).read_text() == "foo\n"
    assert get_outdated_paths(FILES, tmp_path) == []


def test_a_missing_file_is_outdated(tmp_path: Path) -> None:
    assert get_outdated_paths(FILES, tmp_path) == [CORE_FILE, FOO_FILE]


def test_a_hand_edited_file_is_outdated(tmp_path: Path) -> None:
    write_permission_files(FILES, tmp_path)
    (tmp_path / FOO_FILE).write_text("edited\n")

    assert get_outdated_paths(FILES, tmp_path) == [FOO_FILE]


def test_a_plugin_file_without_permissions_is_outdated_and_deleted_on_write(tmp_path: Path) -> None:
    write_permission_files(FILES, tmp_path)
    only_core = {CORE_FILE: "core\n"}

    assert get_outdated_paths(only_core, tmp_path) == [FOO_FILE]

    write_permission_files(only_core, tmp_path)

    assert not (tmp_path / FOO_FILE).exists()
    assert get_outdated_paths(only_core, tmp_path) == []


def _module(name: str, *permissions: Permission) -> ModuleType:
    module = ModuleType(name)
    for permission in permissions:
        setattr(module, permission.name.replace(".", "_"), permission)
    return module


def _by_name(*modules: ModuleType) -> Mapping[str, ModuleType]:
    return {module.__name__: module for module in modules}


def test_a_plugin_owns_a_registered_permission_that_its_module_holds() -> None:
    foo_read = Permission("foo.read")
    modules = _by_name(_module("sparkth.plugins.foo.plugin", foo_read))

    assert get_plugin_permission_names(["sparkth.plugins.foo"], modules, {"foo.read"}) == {"foo": ["foo.read"]}


def test_a_permission_held_outside_the_plugins_package_is_not_the_plugins() -> None:
    bar_read = Permission("bar.read")
    foo_read = Permission("foo.read")
    modules = _by_name(
        _module("sparkth.core.bar", bar_read),
        _module("sparkth.plugins.foo.plugin", foo_read, bar_read),
    )

    owned = get_plugin_permission_names(["sparkth.plugins.foo"], modules, {"bar.read", "foo.read"})

    assert owned == {"foo": ["foo.read"]}


def test_a_permission_that_is_not_registered_is_left_out() -> None:
    modules = _by_name(_module("sparkth.plugins.foo.plugin", Permission("foo.read"), Permission("foo.write")))

    owned = get_plugin_permission_names(["sparkth.plugins.foo"], modules, {"foo.read"})

    assert owned == {"foo": ["foo.read"]}


def test_a_plugin_that_holds_no_permission_of_its_own_has_no_key() -> None:
    bar_read = Permission("bar.read")
    modules = _by_name(_module("sparkth.core.bar", bar_read), _module("sparkth.plugins.foo.plugin", bar_read))

    assert get_plugin_permission_names(["sparkth.plugins.foo"], modules, {"bar.read"}) == {}


def test_core_names_are_the_registered_names_no_plugin_owns_sorted() -> None:
    registered = {"foo.write", "bar.write", "foo.read", "bar.read"}

    assert get_core_permission_names(registered, {"foo": ["foo.read", "foo.write"]}) == ["bar.read", "bar.write"]


def _run_script(frontend_root: Path, *flags: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(frontend_root), *flags], capture_output=True, text=True, cwd=REPO_ROOT
    )


@pytest.fixture(scope="module")
def frontend_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A frontend tree with two plugin directories, filled by one write run of the script."""
    root = tmp_path_factory.mktemp("frontend")
    (root / "plugins" / "pxc").mkdir(parents=True)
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
    # canvas declares no permission, and compose has no directory in this tree.
    assert not (frontend_root / "plugins" / "canvas" / "src").exists()
    assert not (frontend_root / "plugins" / "compose").exists()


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
