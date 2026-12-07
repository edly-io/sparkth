import pytest
from sqlalchemy import BigInteger, SmallInteger, inspect
from sqlalchemy.types import TypeEngine
from sqlmodel import Field
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.permissions.exceptions import InvalidScopeObjectId, PermissionScopeNotFound
from sparkth.core.permissions.scopes import (
    GLOBAL,
    PERMISSION_SCOPES,
    ObjectlessPermissionScope,
    PermissionScope,
    build_scope_path,
    get_permission_scope,
)
from sparkth.core.permissions.scopes.mixins import (
    SCOPE_OBJECT_MODELS,
    ScopeObjectMixin,
    fits_integer_column,
    parse_scope_ids,
    register_scope_object_model,
)
from sparkth.lib.permissions.scopes import GROUP, ROLE, WHITELIST
from tests.permissions.nested_scopes import COURSE, NestedCourse


def test_create_with_unregistered_parent_raises() -> None:
    # A scope's parent must already be registered on the PERMISSION_SCOPES hook; ancestors are
    # never auto-created. The orphan parent is built with the bare (test-only) constructor, so it
    # was never registered, and create() must reject the child before registering it.
    orphan = PermissionScope("orphan-parent", parent=GLOBAL)

    with pytest.raises(PermissionScopeNotFound):
        PermissionScope.create("orphan-child", parent=orphan)


def test_create_rejects_a_second_scope_kind_with_the_same_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(PERMISSION_SCOPES, "_items", dict(PERMISSION_SCOPES._items))
    PermissionScope.create("dup_scope")

    with pytest.raises(ValueError, match="dup_scope"):
        PermissionScope.create("dup_scope")


def test_global_is_objectless_scope() -> None:
    assert isinstance(GLOBAL, ObjectlessPermissionScope)


def test_whitelist_scope_registered_under_global() -> None:
    assert get_permission_scope("whitelist") is WHITELIST
    assert isinstance(WHITELIST, ObjectlessPermissionScope)
    assert WHITELIST.parent is GLOBAL
    assert WHITELIST.get_parents() == [GLOBAL]


def test_role_scope_registered_under_global() -> None:
    # The role scope names one specific role (via scope_object_id), so it is an object-bearing
    # PermissionScope (not an ObjectlessPermissionScope like global/whitelist); it hangs directly
    # off the global root.
    assert get_permission_scope("role") is ROLE
    assert isinstance(ROLE, PermissionScope)
    assert not isinstance(ROLE, ObjectlessPermissionScope)
    assert ROLE.parent is GLOBAL
    assert ROLE.get_parents() == [GLOBAL]
    # A global grant cascades to a role-scoped check; the role itself carries the checked id.
    assert ROLE.scope_chain("role:5") == [("role", "5"), ("global", None)]


def test_group_scope_registered_under_global() -> None:
    # A grant at group:<id> covers one group; a global grant cascades down to it.
    assert get_permission_scope("group") is GROUP
    assert GROUP.scope_chain("group:5") == [("group", "5"), ("global", None)]


class TestPermissionScope:
    # PermissionScope is the concrete, object-bearing scope — the common case.
    def test_validate_object_id_accepts_object_id(self) -> None:
        PermissionScope("s").validate_object_id("42")  # no raise

    def test_validate_object_id_rejects_none(self) -> None:
        with pytest.raises(InvalidScopeObjectId):
            PermissionScope("s").validate_object_id(None)

    def test_validate_names_object_accepts_naming_an_object(self) -> None:
        PermissionScope("s").validate_names_object(True)  # no raise

    def test_validate_names_object_rejects_naming_none(self) -> None:
        with pytest.raises(ValueError):
            PermissionScope("s").validate_names_object(False)


class TestObjectlessPermissionScope:
    def test_validate_object_id_accepts_none(self) -> None:
        ObjectlessPermissionScope("s").validate_object_id(None)  # no raise

    def test_validate_object_id_rejects_object_id(self) -> None:
        with pytest.raises(InvalidScopeObjectId):
            ObjectlessPermissionScope("s").validate_object_id("42")

    def test_validate_names_object_accepts_naming_none(self) -> None:
        ObjectlessPermissionScope("s").validate_names_object(False)  # no raise

    def test_validate_names_object_rejects_naming_an_object(self) -> None:
        with pytest.raises(ValueError):
            ObjectlessPermissionScope("s").validate_names_object(True)


class TestScopeChain:
    def test_objectless_target_includes_objectless_ancestors(self) -> None:
        # WHITELIST (objectless) under GLOBAL (objectless): both appear, each with a NULL id.
        assert WHITELIST.scope_chain(None) == [("whitelist", None), ("global", None)]

    def test_object_target_under_objectless_ancestor(self) -> None:
        course = PermissionScope("course", parent=GLOBAL)
        # The course itself carries the checked id; its objectless ancestor cascades with NULL.
        assert course.scope_chain("course:5") == [("course", "5"), ("global", None)]

    def test_object_bearing_ancestor_does_not_cascade_from_a_single_segment_path(self) -> None:
        # activity -> course -> global. The path names only the activity, and the object-bearing
        # `course` ancestor contributes nothing of its own; only the objectless GLOBAL root cascades.
        # So a course-level grant does NOT reach an activity named by a single-segment path.
        course = PermissionScope("course", parent=GLOBAL)
        activity = PermissionScope("activity", parent=course)
        assert activity.scope_chain("activity:Y") == [("activity", "Y"), ("global", None)]

    def test_no_path_gives_the_scope_itself_without_an_object_then_objectless_ancestors(self) -> None:
        course = PermissionScope("course", parent=GLOBAL)
        assert course.scope_chain(None) == [("course", None), ("global", None)]


def test_build_scope_path_for_root_level_object() -> None:
    org = PermissionScope("org", parent=GLOBAL)

    assert build_scope_path(org, "5") == "org:5"


def test_build_scope_path_appends_to_parent_path() -> None:
    org = PermissionScope("org", parent=GLOBAL)
    course = PermissionScope("course", parent=org)
    quiz = PermissionScope("quiz", parent=course)

    assert build_scope_path(quiz, "777", "org:5/course:123") == "org:5/course:123/quiz:777"


def test_scope_chain_from_path_returns_pairs_leaf_to_root_then_objectless_ancestors() -> None:
    org = PermissionScope("org", parent=GLOBAL)
    course = PermissionScope("course", parent=org)
    quiz = PermissionScope("quiz", parent=course)

    assert quiz.scope_chain("org:5/course:123/quiz:777") == [
        ("quiz", "777"),
        ("course", "123"),
        ("org", "5"),
        ("global", None),
    ]


def test_scope_chain_from_path_keeps_whitelist_style_objectless_ancestors() -> None:
    thing = PermissionScope("thing", parent=WHITELIST)

    assert thing.scope_chain("thing:1") == [("thing", "1"), ("whitelist", None), ("global", None)]


def test_scope_chain_rejects_a_path_ending_at_another_object() -> None:
    org = PermissionScope("org", parent=GLOBAL)
    course = PermissionScope("course", parent=org)
    quiz = PermissionScope("quiz", parent=course)

    with pytest.raises(ValueError):
        course.scope_chain("org:5/course:123/quiz:777")
    with pytest.raises(ValueError):
        GLOBAL.scope_chain("org:5")
    with pytest.raises(ValueError):
        quiz.scope_chain("org:5")


@pytest.mark.parametrize(
    "scope_path",
    [
        "group:1/quiz:777",  # group is not an ancestor of quiz
        "org:5/quiz:777",  # skips the course between org and quiz
        "course:123/org:5/quiz:777",  # ancestors in the wrong order
        "org:5/course:123/course:9/quiz:777",  # an ancestor repeated
    ],
)
def test_scope_chain_rejects_a_path_that_does_not_follow_the_scope_ancestors(scope_path: str) -> None:
    org = PermissionScope("org", parent=GLOBAL)
    course = PermissionScope("course", parent=org)
    quiz = PermissionScope("quiz", parent=course)

    with pytest.raises(ValueError, match="does not follow the ancestors"):
        quiz.scope_chain(scope_path)


def test_scope_chain_skips_objectless_ancestors_when_matching_the_path() -> None:
    org = PermissionScope("org", parent=WHITELIST)
    course = PermissionScope("course", parent=org)

    assert course.scope_chain("org:5/course:123") == [
        ("course", "123"),
        ("org", "5"),
        ("whitelist", None),
        ("global", None),
    ]


@pytest.mark.parametrize("scope_path", ["", "5", "org:5/course"])
def test_scope_chain_rejects_a_segment_without_a_colon(scope_path: str) -> None:
    course = PermissionScope("course", parent=GLOBAL)

    with pytest.raises(ValueError, match="Invalid scope path segment"):
        course.scope_chain(scope_path)


def test_build_scope_path_rejects_an_id_containing_a_slash() -> None:
    org = PermissionScope("org", parent=GLOBAL)

    with pytest.raises(InvalidScopeObjectId):
        build_scope_path(org, "5/course:9")


class _Widget(ScopeObjectMixin, table=True):
    __tablename__ = "test_scope_object_widget"
    scope = PermissionScope("widget", parent=GLOBAL)

    id: int | None = Field(default=None, primary_key=True)


class _CodedThing(ScopeObjectMixin):
    scope = PermissionScope("coded_thing", parent=GLOBAL)
    scope_id_field = "code"
    code: str


class _SecondWidget(ScopeObjectMixin):
    scope = _Widget.scope
    id: int


class _OverridingThing(ScopeObjectMixin):
    scope = PermissionScope("overriding_thing", parent=GLOBAL)
    id: int

    @property
    def scope_id(self) -> str:
        return f"t{self.id}"


def test_a_table_model_is_registered_under_its_scope() -> None:
    assert SCOPE_OBJECT_MODELS.get("widget") is _Widget
    assert SCOPE_OBJECT_MODELS.get(COURSE.name) is NestedCourse


def test_a_class_without_a_table_is_not_registered() -> None:
    assert SCOPE_OBJECT_MODELS.get("coded_thing") is None


def test_a_second_model_for_the_same_scope_is_rejected() -> None:
    with pytest.raises(ValueError):
        SCOPE_OBJECT_MODELS.add_item(_SecondWidget)


def test_a_model_that_overrides_scope_id_is_refused_and_not_registered() -> None:
    with pytest.raises(ValueError, match="scope_id_field"):
        register_scope_object_model(inspect(NestedCourse), _OverridingThing)

    assert SCOPE_OBJECT_MODELS.get("overriding_thing") is None


def test_scope_ids_parse_to_the_id_column_type_and_drop_ids_that_do_not_fit() -> None:
    assert parse_scope_ids(_Widget, ["7", "abc"]) == {"7": 7}


def test_every_spelling_of_a_scope_id_converts_to_the_same_value() -> None:
    assert parse_scope_ids(_Widget, ["7", "07", " 7 ", "+7"]) == {"7": 7, "07": 7, " 7 ": 7, "+7": 7}


def test_scope_ids_outside_the_id_column_range_are_dropped() -> None:
    in_range = str(2**31 - 1)

    assert parse_scope_ids(_Widget, [in_range, str(2**31), str(-(2**31) - 1)]) == {in_range: 2**31 - 1}


@pytest.mark.parametrize(
    ("column_type", "bits"),
    [(SmallInteger(), 16), (BigInteger(), 64)],
    ids=["small_integer", "big_integer"],
)
def test_integer_column_widths_set_the_range_a_value_must_fit(column_type: TypeEngine[object], bits: int) -> None:
    limit = 2 ** (bits - 1)

    assert fits_integer_column(limit - 1, column_type)
    assert fits_integer_column(-limit, column_type)
    assert not fits_integer_column(limit, column_type)
    assert not fits_integer_column(-limit - 1, column_type)


def test_scope_id_reads_the_named_field() -> None:
    assert _CodedThing(code="x9").scope_id == "x9"


async def test_scope_object_derives_scope_path_from_its_id_and_parent_path(session: AsyncSession) -> None:
    root = _Widget(id=7)
    nested = _Widget(id=8, parent_scope_path="org:5")
    session.add_all([root, nested])
    await session.flush()
    session.expunge_all()

    loaded_root = await session.get(_Widget, 7)
    loaded_nested = await session.get(_Widget, 8)

    assert loaded_root is not None
    assert loaded_root.scope_path == "widget:7"
    assert loaded_root.scope_id == "7"
    assert loaded_nested is not None
    assert loaded_nested.scope_path == "org:5/widget:8"


async def test_scope_object_without_an_id_yet_can_be_inserted_with_a_parent_path(session: AsyncSession) -> None:
    widget = _Widget(parent_scope_path="org:5")
    session.add(widget)
    await session.flush()

    assert widget.scope_path == f"org:5/widget:{widget.id}"


def test_validate_flat_accepts_a_scope_with_objectless_ancestors_only() -> None:
    GROUP.validate_flat()
    WHITELIST.validate_flat()


def test_validate_flat_rejects_a_scope_under_an_ancestor_object() -> None:
    with pytest.raises(ValueError):
        COURSE.validate_flat()
