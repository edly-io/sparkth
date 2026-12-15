# Permission Grant Cache Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task,
> inline. Steps use checkbox (`- [ ]`) syntax for tracking. Do not commit: leave the changes uncommitted.

**Goal:** Read a user's permission grants from the database at most once per request. Across requests, read them
from Redis, kept correct by a global generation token that is replaced after every commit that writes grants.

**Architecture:** A new module `sparkth/core/permissions/cache.py` loads a user's whole grant set in one query. It
keeps the set on the session (`session.info`) and in Redis under `permissions:grants:<user_id>`, tagged with the
token in `permissions:generation`. `can`, `batched_can` and `get_accessible_scope_object_ids` answer in memory
from that set. Grant writers mark their session. SQLAlchemy `after_commit` / `after_transaction_end` listeners
replace the token after a marked commit, or drop the mark on rollback. One-shot CLI commands await the replacement
before they return.

**Tech Stack:** Python 3.14, SQLAlchemy 2 / SQLModel async sessions, redis-py asyncio, pydantic 2,
pydantic-settings, pytest + pytest-asyncio.

**Spec:** `/artifacts/spec.md` (copy at `docs/tickets/plane-sparkth-23-every-permission-check-reads-the-databas/`).
Decisions to follow (all in `docs/decisions/`):
- `2026-12-14-plane-SPARKTH-23-a186f9-cache-user-grants-in-redis.md`
- `2026-12-14-plane-SPARKTH-23-a186f9-marked-sessions-bypass-grant-cache.md`
- `2026-12-14-plane-SPARKTH-23-a186f9-bound-grant-cache-redis-calls.md`
- `2026-12-14-plane-SPARKTH-23-a186f9-one-shot-commands-await-grant-cache-invalidation.md`

## Global Constraints

- `PERMISSION_CACHE_TTL: int = 60` (seconds). `0` turns off both the Redis cache and the per-request memo.
- `PERMISSION_CACHE_REDIS_TIMEOUT: float = 0.25` (seconds). Every Redis exchange of the grant cache runs inside
  `asyncio.timeout(...)` with this value.
- Redis keys: entry `permissions:grants:<user_id>` (TTL `PERMISSION_CACHE_TTL`), generation `permissions:generation`
  (no expiry, random `uuid4().hex`).
- Catch only `redis.exceptions.RedisError`, `TimeoutError` and `pydantic.ValidationError`. Log a `warning` naming the
  operation and the user id. Never `except Exception`. A Redis failure never fails or decides a check.
- The test environment defaults to `PERMISSION_CACHE_TTL=0` (`os.environ.setdefault` in `sparkth/lib/testing.py`).
- Follow `.claude/docs/development-guidelines.md`: module-level functions, `get_` names for getters, no nested
  functions, no thin wrappers, no `Any` return, no new `__all__` (only extend the existing ones in `sparkth/lib`),
  functions under 70–80 lines, positional arguments where no keyword is needed.
- Plugins and the CLI import only from `sparkth.lib.*`, never from `sparkth.core.*`.
- Docstrings describe current behaviour and name no other modules, functions or classes. Markdown lines stay
  under 120 characters.
- TDD: each test is written and seen failing before its code.
- No commit steps. The changes stay uncommitted.

## Review Focus

1. **A CLI command that writes grants** (`roles revoke-role`, `groups remove-member`, …) runs under `asyncio.run`,
   which cancels pending tasks: the generation must be replaced before the command exits. Pinned in Task 4.
2. **A savepoint rollback inside a write** (`add_group_member`'s `IntegrityError` path) must not drop the mark for
   earlier writes in the same transaction. Pinned in Task 3 (`test_savepoint_rollback_keeps_the_mark`).
3. **Redis that hangs instead of refusing** must cost at most the timeout, then fall back to the database. Pinned in
   Task 2 (`test_slow_redis_times_out_and_falls_back`).
4. **A corrupt or foreign value at the entry key** (not JSON, wrong shape) must be a miss, not a crash. Pinned in
   Task 2 (`test_malformed_entry_is_a_miss_and_is_rewritten`).
5. **Uncommitted writes must never reach Redis**: a check on a marked session that then rolls back must leave Redis
   untouched. Pinned in Task 3 (`test_marked_session_never_writes_redis`).

---

## File Structure

| File | Responsibility |
|---|---|
| `sparkth/core/config.py` | Two new settings. |
| `sparkth/core/cache.py` | `CacheService.get_many` and `CacheService.store`, which raise `RedisError`. |
| `sparkth/core/permissions/cache.py` (new) | Grant-set load, memo, Redis entry and generation, session marking, commit listeners, wait helper. |
| `sparkth/core/permissions/engine.py` | `can`, `batched_can`, `get_accessible_scope_object_ids` answer from the cached set. |
| `sparkth/core/permissions/{grants,groups,roles}.py` | Each grant writer marks its session before its first write. |
| `sparkth/lib/permissions/__init__.py` | Exposes `wait_for_grant_cache_invalidation`. |
| `sparkth/cli/{roles,groups,users}.py` | Each grant-writing coroutine awaits the invalidation as its last step. |
| `sparkth/lib/testing.py` | Test default `PERMISSION_CACHE_TTL=0`, `FakeRedis.mget` + `set_delay`, `grant_cache` fixture. |
| `.env`, `docs/reference/configuration.md`, `docs/guides/permissions.md`, `CLAUDE.md` | Docs. |
| `tests/core/test_cache.py` (new) | `CacheService` additions. |
| `tests/permissions/test_grant_cache.py` (new) | Read path, Redis failures, TTL, generation. |
| `tests/permissions/test_cached_decisions.py` (new) | Existing decision cases rerun with the cache on. |
| `tests/permissions/test_grant_cache_invalidation.py` (new) | Every writer invalidates. Rollback and savepoint cases. |
| `tests/cli/test_{roles,groups,users}.py` | The CLI replaces the generation before it returns. |

### Writer table (confirmed against the code)

`rg` over `sparkth/` finds writes to `RoleAssignment`, `GroupRoleAssignment`, `GroupMembership` and
`RolePermission`, and deletes of `Role` / `Group`, only in these functions. API routes and the CLI call them.

| File | Function | Where `mark_grants_written(session)` goes |
|---|---|---|
| `grants.py` | `_create_bulk_role_assignments` | after the empty-`user_ids` return, before `begin_nested` (covers `assign_role_to_users`, `assign_role_to_user`, `assign_default_roles`) |
| `grants.py` | `revoke_role` | first line after `validate_object_id` |
| `grants.py` | `delete_grants_at_object` | first line |
| `groups.py` | `add_group_member` | after the `existing is not None` return, before `begin_nested` |
| `groups.py` | `remove_group_member` | first line |
| `groups.py` | `_create_bulk_group_role_assignments` | after the empty-`group_ids` return, before `begin_nested` |
| `groups.py` | `revoke_role_from_group` | first line |
| `groups.py` | `delete_group` | right after `get_group(...)`, before `delete_grants_at_object` (covers `_delete_group_dependents`) |
| `roles.py` | `_grant_permissions` | first line (covers `create_role` and `update_role_permissions`) |
| `roles.py` | `_revoke_permissions` | after the empty-list return |
| `roles.py` | `delete_role` | right after `_get_changeable_role(...)` (covers `_delete_role_dependents`) |

The test helpers in `sparkth/lib/testing.py` that `session.add` grant rows directly (`add_role_assignment`,
`assign_through_group`, …) stay unmarked. They are test setup, the suite runs with the cache off, and marking them
would change no answer.

---

### Task 1: Settings, raising `CacheService` methods, test scaffolding

**Files:**
- Modify: `sparkth/core/config.py:118-119`
- Modify: `sparkth/core/cache.py`
- Modify: `sparkth/lib/testing.py:24-27` (env default), `:611-652` (`FakeRedis`, new `grant_cache` fixture)
- Modify: `.env` (after the `REDIS_URL` block, line 79), `docs/reference/configuration.md`, `CLAUDE.md`
- Test: `tests/core/test_cache.py` (new)

**Interfaces:**
- Produces:
  - `Settings.PERMISSION_CACHE_TTL: int = 60`, `Settings.PERMISSION_CACHE_REDIS_TIMEOUT: float = 0.25`
  - `async def CacheService.get_many(self, keys: list[str]) -> list[str | None]`. MGET. Raises `RedisError`.
  - `async def CacheService.store(self, key: str, value: str, ttl: int | None, *, only_if_missing: bool = False) -> bool`.
    SET with `ex=ttl` (`None` means no expiry) and `nx=only_if_missing`. Returns whether the value was stored.
    Raises `RedisError`.
  - `FakeRedis.mget(keys: list[str]) -> list[str | None]`. `FakeRedis.set_delay: float = 0.0`: when above 0,
    `set` sleeps that long before it stores.
  - fixture `grant_cache(fake_redis, monkeypatch) -> FakeRedis`: sets `get_settings().PERMISSION_CACHE_TTL` to `60`
    and returns `fake_redis`.

- [ ] **Step 1: Write the failing tests** in `tests/core/test_cache.py`. Build a `CacheService("redis://unused")`
  and set its `_redis` to a `FakeRedis` (or to a small class whose methods raise `RedisConnectionError`):

```python
async def test_get_many_returns_values_in_key_order_with_none_for_missing() -> None:
    # store {"a": "1", "c": "3"}
    assert await service.get_many(["a", "b", "c"]) == ["1", None, "3"]

async def test_store_sets_the_ttl_and_none_means_no_expiry() -> None:
    assert await service.store("k", "v", 60) is True
    assert fake.ttls["k"] == 60
    assert await service.store("g", "v", None) is True
    assert fake.ttls["g"] is None

async def test_store_only_if_missing_keeps_the_existing_value() -> None:
    await service.store("g", "first", None, only_if_missing=True)
    assert await service.store("g", "second", None, only_if_missing=True) is False
    assert fake.store["g"] == "first"

async def test_get_many_and_store_raise_redis_errors() -> None:
    # _redis whose mget / set raise RedisConnectionError
    with pytest.raises(RedisError):
        await service.get_many(["a"])
    with pytest.raises(RedisError):
        await service.store("a", "1", 60)

def test_permission_cache_settings_default() -> None:
    fields = Settings.model_fields
    assert fields["PERMISSION_CACHE_TTL"].default == 60
    assert fields["PERMISSION_CACHE_REDIS_TIMEOUT"].default == 0.25
```

- [ ] **Step 2: Run** `uv run pytest tests/core/test_cache.py -v -n0`. Expected: FAIL (`AttributeError: get_many`,
  missing fields).
- [ ] **Step 3: Implement.**
  - Add the two settings under `REDIS_KEY_TTL`, with a one-line comment each.
  - Add `get_many` and `store` to `CacheService`, after `set`. Each calls `await self.connect()`, raises
    `RuntimeError("Failed to establish Redis connection")` when `_redis` is still `None` (as `get` does), and lets
    `RedisError` propagate. Each gets a docstring that says it raises instead of swallowing.
  - Add `mget` and `set_delay` to `FakeRedis`. Add the `grant_cache` fixture after `fake_redis`. Its docstring says
    it turns the permission grant cache on with a 60-second TTL over an in-memory Redis.
  - Add `os.environ.setdefault("PERMISSION_CACHE_TTL", "0")` next to the other `setdefault` lines, with a comment:
    tests run with the grant cache off, and a test turns it on with the `grant_cache` fixture.
- [ ] **Step 4: Docs for the settings.**
  - `.env`: a `# Permission grant cache` block after the Redis block, with `PERMISSION_CACHE_TTL=60` and
    `PERMISSION_CACHE_REDIS_TIMEOUT=0.25`. The comments say: seconds a user's cached grants are trusted at most,
    `0` turns caching off; and seconds each Redis call of a permission check may take before the check falls back
    to the database.
  - `docs/reference/configuration.md`: new `## Permissions` section with `### PERMISSION_CACHE_TTL` and
    `### PERMISSION_CACHE_REDIS_TIMEOUT`, each with Type / Default bullets and two or three lines. Link the
    permissions guide's "How quickly changes take effect" section (written in Task 4).
  - `CLAUDE.md`, Test Layout "How the suite is wired" list: after the bullet about the three required `Settings`
    fields, add a bullet saying `sparkth/lib/testing.py` also defaults `PERMISSION_CACHE_TTL` to `0`. The grant cache
    is off in tests, and a test that exercises it uses the `grant_cache` fixture.
- [ ] **Step 5: Run** `uv run pytest tests/core/test_cache.py tests/api/v1/test_auth_password_reset.py -v -n0`.
  Expected: PASS.

---

### Task 2: Grant cache read path, and the engine reading through it

**Files:**
- Create: `sparkth/core/permissions/cache.py`
- Modify: `sparkth/core/permissions/engine.py` (module docstring; lines 72-99 import the moved membership select;
  `can` 102-125; remove `_select_grants_with_permissions` / `_select_user_grants` 168-200; `get_accessible_scope_object_ids`
  203-220; `batched_can` 239-264 and its `ponytail` comment)
- Test: `tests/permissions/test_grant_cache.py`, `tests/permissions/test_cached_decisions.py` (both new)

**Interfaces:**
- Consumes: Task 1's `get_many`, `store`, settings, `grant_cache`.
- Produces (in `sparkth/core/permissions/cache.py`):
  - `class UserGrant(NamedTuple)`: `permission: str`, `scope: str`, `scope_object_id: str | None`
  - `def get_active_membership_group_ids_select(user_id: int | None) -> SelectOfScalar[int]`. Moved from engine's
    `_active_membership_group_ids`. The engine imports it from here, so the import goes one way: engine → cache.
  - `async def get_user_grants(user_id: int | None, session: AsyncSession) -> frozenset[UserGrant]`
  - Session-info key constants (module-private): `_MEMO_KEY`, `_MARK_KEY`, `_BYPASS_KEY`. Task 3 uses them.

- [ ] **Step 1: Write the failing read-path tests** in `tests/permissions/test_grant_cache.py`. Every test uses
  `grant_cache` unless it says otherwise. Count queries by spying on `session.exec`, as
  `test_batched_can.py::test_runs_one_query_for_many_checks` does. A "new session" is
  `async with session_scope() as other:` from `sparkth.lib.db`.

| Test | Assertion |
|---|---|
| `test_one_query_for_many_checks_on_one_session` | 2×`can` + `batched_can` + `get_accessible_scope_object_ids` for one user → `spy.call_count == 1` |
| `test_warm_entry_answers_a_new_session_without_a_query` | warm on session A; on new session B the same checks → `spy.call_count == 0`, same answers |
| `test_entry_is_stored_with_the_ttl_and_current_generation` | after one check: `grant_cache.ttls[f"permissions:grants:{uid}"] == 60`; the entry JSON's `generation` equals `grant_cache.store["permissions:generation"]` |
| `test_missing_generation_is_created_before_caching` | empty store → after a check `"permissions:generation" in grant_cache.store` and `grant_cache.ttls["permissions:generation"] is None` |
| `test_entry_under_an_old_generation_is_ignored_and_rewritten` | warm; set generation to `"new"` → next check on a new session runs 1 query, and the entry's generation becomes `"new"` |
| `test_malformed_entry_is_a_miss_and_is_rewritten` | entry value `"not json"`, then `'{"x": 1}'` → right answer, 1 query, warning in `caplog`, entry now valid |
| `test_direct_database_change_waits_for_the_ttl` | warm (allowed); soft-delete the assignment row directly and commit on an unmarked session → new session still allowed; `del grant_cache.store[entry_key]` (expiry) → refused |
| `test_redis_down_falls_back_to_the_database` | `_redis` whose every method raises `RedisConnectionError` → right answers, `"Permission grant cache"` warning in `caplog`, no exception; mget called once per session (one call, then the check gives up) |
| `test_slow_redis_times_out_and_falls_back` | `_redis.mget` sleeps 1 s; monkeypatch `PERMISSION_CACHE_REDIS_TIMEOUT` to `0.01` → right answer in under 0.5 s, warning logged, no store attempted |
| `test_disabled_cache_makes_no_redis_call_and_no_memo` | no `grant_cache` (TTL 0), `fake_redis` → `fake_redis.store == {}`; two `can` calls on one session → `spy.call_count == 2` |
| `test_path_leaf_of_another_scope_raises_without_a_query` | `can(user, GROUP_READ, GROUP, "role:5", session)` raises `ValueError`, `spy.call_count == 0` |

- [ ] **Step 2: Write `tests/permissions/test_cached_decisions.py`.** It imports by name every `async def test_*`
  from `tests/permissions/test_batched_can.py`, `test_group_resolution.py` and
  `test_accessible_scope_object_ids.py`, each with `# noqa: F401`. It also has a module-level autouse fixture:

```python
@pytest.fixture(autouse=True)
def _cache_on(grant_cache: FakeRedis) -> None:
    """Run every imported decision case with the grant cache on."""
```

  Leave out `test_no_checks_returns_an_empty_list_without_a_query` only if it needs a change. It should not: an
  empty `batched_can` must still return before any load.
- [ ] **Step 3: Run** `uv run pytest tests/permissions/test_grant_cache.py tests/permissions/test_cached_decisions.py -v -n0`.
  Expected: `test_grant_cache.py` FAILS (no Redis keys written, several queries). `test_cached_decisions.py` passes
  for now, since the engine ignores the cache. It must still pass after Step 4.
- [ ] **Step 4: Implement `cache.py`.** The module docstring explains the memo, the Redis entry, the generation and
  the TTL. Register the listeners from Task 3 here too, but write them in Task 3. Functions:
  - `_select_all_user_grants(user_id: int | None) -> Select[tuple[str, str, str | None]]`: `engine.py`'s
    `_select_user_grants` union (own + active-group assignments, joined to `RolePermission`, `is_deleted == False`)
    with the permission and scope filters dropped.
  - `async def _load_user_grants(user_id, session) -> frozenset[UserGrant]`: exactly one `session.exec`.
  - `get_user_grants`, in this order:
    1. If `PERMISSION_CACHE_TTL == 0` or `user_id is None`, return `_load_user_grants`. No memo, no Redis.
    2. If `session.info[_MEMO_KEY]` (a `dict[int, frozenset[UserGrant]]`) holds the user, return it.
    3. If `session.info` has `_MARK_KEY` or `_BYPASS_KEY`, load from the database (no Redis). Otherwise call
       `_get_user_grants_through_redis`.
    4. Memo the result and return it.
  - `async def _get_user_grants_through_redis(user_id: int, session: AsyncSession) -> frozenset[UserGrant]`:
    1. Inside `asyncio.timeout(settings.PERMISSION_CACHE_REDIS_TIMEOUT)`:
       `get_many(["permissions:generation", entry_key])`.
       - If the entry parses and its generation equals the token, return its grants.
       - If the token is missing, call `_get_or_create_generation()`: `store(GEN, uuid4().hex, None,
         only_if_missing=True)`; when that returns `False`, `get_many([GEN])` reads the winner.
    2. On `RedisError` / `TimeoutError`: log a warning and return the database load, with no store attempt.
    3. Otherwise load from the database. Then, in a second `asyncio.timeout`, call
       `store(entry_key, payload, PERMISSION_CACHE_TTL)` under the token read in step 1. On `RedisError` /
       `TimeoutError`, log a warning and still return the grants.
    Split the function if it grows past ~40 lines: `_get_cached_grants_or_none(entry, generation)` for parsing, and
    `_store_user_grants(user_id, generation, grants)`.
  - Entry format: a pydantic model `_GrantCacheEntry(BaseModel)` with `generation: str` and
    `grants: list[UserGrant]`. Parse with `model_validate_json`. Catch only `pydantic.ValidationError`, which also
    covers bad JSON. Log a warning and treat the entry as a miss.
  - The warning text starts with `"Permission grant cache"` and names the operation (`read`, `store`) and the user id.
  - The Redis client is `get_cache_service(settings.REDIS_URL, settings.REDIS_KEY_TTL)`, called inline (the same
    key the `fake_redis` fixture patches).
- [ ] **Step 5: Rewire the engine.**
  - `_group_role_ids_at_scope` uses `get_active_membership_group_ids_select`.
  - `can`: compute `scope_chain = permission_scope.scope_chain(scope_path)` first, which raises `ValueError` before
    any load. Then `grants = await get_user_grants(user.id, session)`. Return whether any grant has
    `grant.permission == permission.name and (grant.scope, grant.scope_object_id) in scope_chain`. This is exactly
    today's SQL rule. Do **not** use `_check_permission_grant`'s looser no-path rule here.
  - `get_accessible_scope_object_ids`: compute `scope_names` from `scope_chain(None)`. Pass `_reduce_grant_rows` the
    `(scope, object id)` pairs of the grants that match the permission and fall in `scope_names`.
  - `batched_can`: return `[]` for no checks before any load. Compute every `scope_chain(path)` first (to keep
    the `ValueError`). Load once, group by permission, then answer with `_check_permission_grant` as today. Delete
    the `ponytail` comment.
  - Delete `_select_grants_with_permissions` and `_select_user_grants`, now unused.
  - Update the module docstring and the three docstrings. A user's grants are read once per session and may come
    from a shared cache that is replaced when grants change and expires after a bounded delay. The functions still
    raise `ValueError` for a path whose leaf names another scope.
- [ ] **Step 6: Run** `uv run pytest tests/permissions -v -n0`. Expected: PASS, including the unchanged
  `test_batched_can.py::test_runs_one_query_for_many_checks` and `test_no_checks_returns_an_empty_list_without_a_query`.

---

### Task 3: Writers mark the session, and commits replace the generation

**Files:**
- Modify: `sparkth/core/permissions/cache.py`
- Modify: `sparkth/core/permissions/grants.py`, `groups.py`, `roles.py` (the writer table above)
- Test: `tests/permissions/test_grant_cache_invalidation.py` (new)

**Interfaces:**
- Consumes: Task 2's `get_user_grants` and the session-info keys.
- Produces (in `cache.py`):
  - `def mark_grants_written(session: AsyncSession) -> None`: sets `session.info[_MARK_KEY] = True` and clears
    `session.info[_MEMO_KEY]`.
  - `async def wait_for_grant_cache_invalidation() -> None`: awaits every pending replacement task whose
    `get_loop()` is the running loop (`asyncio.gather`). It skips tasks of another, closed loop, which per-test event
    loops can leave behind. Returns at once when none is pending.

- [ ] **Step 1: Write the failing tests** in `tests/permissions/test_grant_cache_invalidation.py`, all with
  `grant_cache`. Each acceptance test follows the same pattern:
  1. Warm the user's entry with a check on a new session.
  2. Call the service on another new session and commit, or for the functions that commit themselves, just call them.
  3. `await wait_for_grant_cache_invalidation()`.
  4. Check on a third new session.

| Test | Change | Expected next check |
|---|---|---|
| `test_revoke_role_refuses_next_check` | `revoke_role` | refused |
| `test_assign_role_to_user_allows_next_check` | `assign_role_to_user` | allowed |
| `test_group_role_assign_and_revoke_follow` | `assign_role_to_group`, then `revoke_role_from_group` | allowed, then refused |
| `test_group_membership_add_and_remove_follow` | `add_group_member`, then `remove_group_member` | allowed, then refused |
| `test_role_permission_removed_refuses_every_holder` | `update_role_permissions` drops the permission; one direct and one group holder | both refused |
| `test_role_permission_added_allows_holder` | `update_role_permissions` adds it | allowed |
| `test_delete_role_refuses_holder` | `delete_role` | refused |
| `test_delete_group_refuses_member` | `delete_group` | refused |
| `test_delete_grants_at_object_refuses_holder` | `delete_grants_at_object(GROUP, "7")` with a grant at `group:7` | `can(..., GROUP, "group:7")` refused |
| `test_same_session_write_is_seen_before_commit` | check (allowed), `revoke_role` on the **same** session, no commit | same-session check refused |
| `test_rollback_leaves_the_generation_unchanged` | `revoke_role`, then `session.rollback()` | generation string unchanged; the mark is gone (`session.info` has no mark key) |
| `test_marked_session_never_writes_redis` | warm nothing; `revoke_role` then a check on the same session, then rollback | `f"permissions:grants:{uid}" not in grant_cache.store` |
| `test_savepoint_rollback_keeps_the_mark` | `mark_grants_written(s)`; `async with s.begin_nested()` that raises and is caught; `s.commit()` | generation replaced |
| `test_committed_session_bypasses_redis` | `revoke_role` + commit on session A, no wait; check on A | refused; `spy.call_count == 1` (database, not the old Redis entry) |
| `test_commit_with_cache_off_touches_no_redis` | `fake_redis` only (TTL 0); `create_role(..., permissions=[...])` commits | `fake_redis.store == {}` |
| `test_replacement_failure_is_logged_not_raised` | `_redis.set` raises `RedisConnectionError`; `revoke_role` + commit + wait | no exception; warning in `caplog` |

- [ ] **Step 2: Run** `uv run pytest tests/permissions/test_grant_cache_invalidation.py -v -n0`. Expected: FAIL
  (`ImportError: wait_for_grant_cache_invalidation`, then stale answers).
- [ ] **Step 3: Implement in `cache.py`.**
  - `mark_grants_written` and `wait_for_grant_cache_invalidation` as in Interfaces.
  - `_PENDING_REPLACEMENTS: set[asyncio.Task[None]]`. This is the strong reference: add each task and drop it with
    `task.add_done_callback(_PENDING_REPLACEMENTS.discard)`.
  - `async def _replace_generation() -> None`: inside `asyncio.timeout(...)`, call
    `store("permissions:generation", uuid4().hex, None)`. On `RedisError` / `TimeoutError`, log a warning with the
    operation `replace generation`.
  - `def _on_after_commit(sync_session: Session) -> None`: does nothing unless `sync_session.info` has the mark and
    `PERMISSION_CACHE_TTL > 0`. Otherwise it sets `_BYPASS_KEY`, then `asyncio.get_running_loop().create_task(
    _replace_generation())`. With no running loop (`RuntimeError`), it logs a warning: the TTL bounds the change.
  - `def _on_after_transaction_end(sync_session: Session, transaction: SessionTransaction) -> None`: does nothing
    unless `transaction.parent is None` (the root transaction, never a savepoint). If the session is marked, it pops
    `_MARK_KEY` and clears the memo. After a rollback the memo may hold uncommitted grants. After a commit,
    clearing it costs one more read at most.
  - Register both at import with `event.listen(Session, "after_commit", ...)` and
    `event.listen(Session, "after_transaction_end", ...)` on `sqlalchemy.orm.Session`, which covers SQLModel's
    subclass. `after_commit` fires before the root `after_transaction_end`, so the bypass is set while the mark still
    exists.
- [ ] **Step 4: Mark the writers** as the writer table says. Import `mark_grants_written` from
  `sparkth.core.permissions.cache` in each module. In each touched function's docstring, add one sentence: the
  change reaches permission checks once the caller's transaction commits. Keep it to one sentence, and name no
  function.
- [ ] **Step 5: Run** `uv run pytest tests/permissions tests/api/v1/permissions tests/cli -v -n0`. Expected: PASS.

---

### Task 4: CLI waits for the invalidation, public helper, permissions guide

**Files:**
- Modify: `sparkth/lib/permissions/__init__.py` (import + `__all__` entry)
- Modify: `sparkth/cli/roles.py` (`_assign_role`, `_revoke_role`), `sparkth/cli/groups.py` (`_add_member`,
  `_remove_member`, `_assign_role_to_group`, `_revoke_role_from_group`), `sparkth/cli/users.py` (`_create_user`)
- Modify: `docs/guides/permissions.md` (new section before `## Extending the permission system`, line 466, and
  one bullet inside it)
- Test: `tests/cli/test_roles.py`, `tests/cli/test_groups.py`, `tests/cli/test_users.py`

**Interfaces:**
- Consumes: Task 3's `wait_for_grant_cache_invalidation`. Task 1's `grant_cache` and `FakeRedis.set_delay`.
- Produces: `sparkth.lib.permissions.wait_for_grant_cache_invalidation`.

- [ ] **Step 1: Write the failing CLI tests.** Each uses `grant_cache` and runs the module's existing seeding:
  - roles: `cli_session` + `_seed_user_and_role`, plus an assignment for the revoke case.
  - groups: `_seed_user_and_group`; monkeypatch `get_plugin_loader` for the role commands, as the existing tests do.
  - users: the `existing_user` default roles.

  Then each test:
  1. Awaits `wait_for_grant_cache_invalidation()`, so seeding commits cannot replace the token later.
  2. Sets `grant_cache.store["permissions:generation"] = "old"` and `grant_cache.set_delay = 0.05`.
  3. Awaits the command coroutine.
  4. Asserts straight away, with no other await, `grant_cache.store["permissions:generation"] != "old"`.

  Without the wait, the delayed replacement task is still pending when the coroutine returns. Under `asyncio.run`
  it would be cancelled.

  - `tests/cli/test_roles.py`: `test_assign_role_replaces_the_grant_cache_generation`,
    `test_revoke_role_replaces_the_grant_cache_generation`
  - `tests/cli/test_groups.py`: `test_add_member_replaces_the_grant_cache_generation`,
    `test_remove_member_replaces_the_grant_cache_generation`,
    `test_assign_role_to_group_replaces_the_grant_cache_generation`,
    `test_revoke_role_from_group_replaces_the_grant_cache_generation`
  - `tests/cli/test_users.py`: `test_create_user_replaces_the_grant_cache_generation`
- [ ] **Step 2: Run** `uv run pytest tests/cli -v -n0`. Expected: the seven new tests FAIL with the generation still
  `"old"`, and every other CLI test passes.
- [ ] **Step 3: Implement.**
  - Expose `wait_for_grant_cache_invalidation` from `sparkth/lib/permissions/__init__.py`: import it from
    `sparkth.core.permissions.cache` and add it to `__all__`. Extend the module docstring by one paragraph:
    a one-shot command or script that changes grants awaits it before its event loop closes.
  - In each of the seven coroutines, add `await wait_for_grant_cache_invalidation()` as the last statement:
    - in the six `roles` / `groups` coroutines, after the `async with session_scope()` block, inside
      `cli_audit_context()`;
    - in `_create_user`, after `_create_user_in_session(...)`.

    The early `typer.Exit` paths raise before any commit, so they need no wait. Add one sentence to each docstring:
    the command waits until permission checks see the change.
- [ ] **Step 4: Run** `uv run pytest tests/cli -v -n0`. Expected: PASS.
- [ ] **Step 5: Permissions guide.** Add `## How quickly changes take effect` before
  `## Extending the permission system`. It says:
  - Each user's grants are read once per request and cached per user in Redis.
  - A change made through Sparkth (the API or the CLI) takes effect on the next request after it commits.
  - Any other change (a migration, SQL run by hand, or Redis failing during the change) takes effect within
    `PERMISSION_CACHE_TTL` seconds, 60 by default.
  - If Redis is down or slow, checks read the database, after at most `PERMISSION_CACHE_REDIS_TIMEOUT` seconds.
  - `PERMISSION_CACHE_TTL=0` turns caching off.

  In "Extending the permission system", add a bullet:
  - New code that writes role assignments, group role assignments, group memberships or role permissions, or
    deletes a role or group, marks its session before its first write.
  - A one-shot command that does so awaits `wait_for_grant_cache_invalidation()` from `sparkth.lib.permissions`
    before it returns.

  Lines stay under 120 characters.

---

### Task 5: Full verification

- [ ] **Step 1:** `make test.backend.pytest`. Expected: all pass. This covers spec AC 13: the route-gate suites
  `tests/permissions/test_dependency.py`, `tests/core/test_plugin_route_gates.py` and the plugin route tests run
  unchanged.
- [ ] **Step 2:** `make lint` or the repo's mypy / ruff targets (`make help`). Expected: `mypy --strict` and ruff are
  clean. The `# noqa: F401` imports in `test_cached_decisions.py` are the only suppressions added.
- [ ] **Step 3:** `make docs`. Expected: it builds. The new `cache.py` and the changed docstrings render.
- [ ] **Step 4 (manual, ticket's "how to observe"):** run the backend with Redis and SQL echo on. Call a gated
  route twice as one user: the grant query runs once. Then:
  1. Revoke the role with `make cli -- roles revoke-role ...`.
  2. Call the route again: 403 at once.
  3. `redis-cli GET permissions:generation` shows a new token.

## Risks

- **Listener scheduling from a greenlet.** `after_commit` runs in SQLAlchemy's greenlet on the loop thread, so
  `asyncio.get_running_loop()` works. The `RuntimeError` branch only covers a sync session outside a loop.
- **Cross-loop tasks in tests.** Per-test event loops can leave a finished or cancelled task in
  `_PENDING_REPLACEMENTS`. The loop filter in `wait_for_grant_cache_invalidation` avoids "attached to a different loop"
  errors.
- **Long-lived sessions.** The memo lives as long as the session. A session held across many requests (none known
  today) would not see other requests' changes until it ends or writes grants itself.
- **Window after commit.** Another request may read the old entry for one Redis round trip after a commit, before
  the replacement lands. The decision records accept this.
- **Grant-set size.** The whole set is cached per user, with no size cap. This assumes hundreds of grants per user,
  not hundreds of thousands.
- **Global invalidation.** Every grant write drops every user's entry. Writes are rare. The cost is one database
  read per active user afterwards.

## Docs to update

CLAUDE.md
