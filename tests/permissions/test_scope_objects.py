import pytest

from sparkth.core.permissions.exceptions import InvalidScopeObjectId
from sparkth.lib.permissions.scopes import GLOBAL, PermissionScope, PermissionScopeObject


def test_path_of_an_object_with_no_parent_path_is_one_segment() -> None:
    org = PermissionScope("org", parent=GLOBAL)

    assert PermissionScopeObject(org, "5").path == "org:5"


def test_path_of_an_object_follows_its_parent_path() -> None:
    org = PermissionScope("org", parent=GLOBAL)
    course = PermissionScope("course", parent=org)
    quiz = PermissionScope("quiz", parent=course)

    assert PermissionScopeObject(quiz, "777", parent_path="org:5/course:123").path == "org:5/course:123/quiz:777"


def test_path_rejects_an_id_containing_a_slash() -> None:
    org = PermissionScope("org", parent=GLOBAL)

    with pytest.raises(InvalidScopeObjectId):
        PermissionScopeObject(org, "5/course:9").path
