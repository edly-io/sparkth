"""A permission keeps what it says it is for: a label, a description, a category, its scopes and its risks."""

from pathlib import Path

import pytest

import sparkth.core.permissions as core_permissions
from sparkth.core.permissions import PERMISSIONS, Permission, get_permission
from sparkth.core.permissions.enums import PermissionRisk
from sparkth.core.permissions.scopes import GLOBAL, GROUP, PLUGIN, ROLE, USER, WHITELIST, PermissionScope
from sparkth.lib.testing import get_marked_messages


@pytest.fixture(autouse=True)
def _restore_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    # A permission created here registers on the shared hook; restore it after each test.
    monkeypatch.setattr(PERMISSIONS, "_items", dict(PERMISSIONS._items))


def test_a_permission_keeps_the_information_it_is_created_with() -> None:
    viewing = Permission.create("submission.view", "See assignments", "Open submissions.", "Courses", (GLOBAL,))
    Permission.create(
        "submission.grade",
        "Grade assignments",
        "Mark submissions and give feedback.",
        "Courses",
        (USER,),
        risks=(PermissionRisk.DELETES,),
        requires=(viewing,),
    )

    permission = get_permission("submission.grade")
    assert (permission.label, permission.description, permission.category) == (
        "Grade assignments",
        "Mark submissions and give feedback.",
        "Courses",
    )
    assert permission.scopes == (USER,)
    assert (permission.risks, permission.requires) == ((PermissionRisk.DELETES,), (viewing,))


def test_a_permission_can_be_granted_at_its_scopes_and_at_every_parent_of_them() -> None:
    org = PermissionScope("org", parent=GLOBAL)
    course = PermissionScope("course", parent=org)
    quiz = PermissionScope("quiz", parent=course)

    permission = Permission("quiz.grade", scopes=(course,))

    assert permission.get_grantable_permission_scopes() == {course, org, GLOBAL}
    assert permission.is_grantable_at(course) and permission.is_grantable_at(GLOBAL)
    assert not permission.is_grantable_at(quiz)


def test_a_permission_with_several_scopes_can_be_granted_at_the_parents_of_each() -> None:
    org = PermissionScope("org", parent=GLOBAL)
    course = PermissionScope("course", parent=org)
    team = PermissionScope("team", parent=org)

    permission = Permission("report.read", scopes=(course, team))

    assert permission.get_grantable_permission_scopes() == {course, team, org, GLOBAL}


def test_a_permission_not_allowed_at_parent_scopes_can_be_granted_only_at_its_scopes() -> None:
    org = PermissionScope("org", parent=GLOBAL)
    course = PermissionScope("course", parent=org)

    permission = Permission("quiz.grade", scopes=(org, course), allowed_at_parent_scopes=False)

    assert permission.get_grantable_permission_scopes() == {org, course}
    assert not permission.is_grantable_at(GLOBAL)


def test_create_rejects_a_second_permission_with_the_same_name() -> None:
    Permission.create("dup.check", "Check", "Check things.", "Testing", (GLOBAL,))

    with pytest.raises(ValueError, match="dup.check"):
        Permission.create("dup.check", "Check", "Check things.", "Testing", (GLOBAL,))


CORE_PERMISSIONS = [
    "email.whitelist.read",
    "email.whitelist.create",
    "email.whitelist.delete",
    "role.create",
    "role.read",
    "role.update",
    "role.delete",
    "role.assign",
    "role.revoke",
    "group.create",
    "group.read",
    "group.update",
    "group.delete",
    "group.member.add",
    "group.member.remove",
    "permission.read",
    "analytics.read",
    "audit.read",
    "user.read",
    "llm.config.create",
    "llm.config.read",
    "llm.config.update",
    "llm.config.delete",
    "plugin.use",
    "plugin.manage",
    "file.upload",
]

RISKS = {
    "role.create": {PermissionRisk.DELEGATES_ACCESS},
    "role.update": {PermissionRisk.DELEGATES_ACCESS},
    "role.assign": {PermissionRisk.DELEGATES_ACCESS},
    "group.update": {PermissionRisk.DELEGATES_ACCESS},
    "group.member.add": {PermissionRisk.DELEGATES_ACCESS},
    "role.read": {PermissionRisk.PRIVATE_DATA},
    "group.read": {PermissionRisk.PRIVATE_DATA},
    "user.read": {PermissionRisk.PRIVATE_DATA},
    "audit.read": {PermissionRisk.PRIVATE_DATA},
    "role.delete": {PermissionRisk.DELETES},
    "group.delete": {PermissionRisk.DELETES},
    "email.whitelist.delete": {PermissionRisk.DELETES},
}

# The one scope each core permission declares; one not listed declares global.
SCOPES = {
    "email.whitelist.read": WHITELIST,
    "email.whitelist.create": WHITELIST,
    "email.whitelist.delete": WHITELIST,
    "role.read": ROLE,
    "role.update": ROLE,
    "role.delete": ROLE,
    "role.assign": ROLE,
    "role.revoke": ROLE,
    "group.read": GROUP,
    "group.update": GROUP,
    "group.delete": GROUP,
    "group.member.add": GROUP,
    "group.member.remove": GROUP,
    "analytics.read": PLUGIN,
    "plugin.use": PLUGIN,
    "plugin.manage": PLUGIN,
    "llm.config.create": USER,
    "llm.config.read": USER,
    "llm.config.update": USER,
    "llm.config.delete": USER,
    "file.upload": USER,
}


@pytest.mark.parametrize("name", CORE_PERMISSIONS)
def test_a_core_permission_has_a_label_a_description_and_a_category(name: str) -> None:
    permission = get_permission(name)
    assert permission.label and permission.description and permission.category


@pytest.mark.parametrize("name", CORE_PERMISSIONS)
def test_a_core_permission_carries_the_risks_decided_for_it(name: str) -> None:
    permission = get_permission(name)
    assert set(permission.risks) == RISKS.get(name, set())


@pytest.mark.parametrize("name", CORE_PERMISSIONS)
def test_a_core_permission_declares_the_scope_decided_for_it(name: str) -> None:
    assert get_permission(name).scopes == (SCOPES.get(name, GLOBAL),)


def test_core_permission_text_is_marked_for_translation() -> None:
    extracted = get_marked_messages(Path(core_permissions.__file__).parent)

    for name in CORE_PERMISSIONS:
        permission = get_permission(name)
        assert {permission.label, permission.description, permission.category} <= extracted, name
