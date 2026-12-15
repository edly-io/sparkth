# Spec: cache permission grants (plane:SPARKTH-23)

## Intent

Every permission check reads the database today. `can()` runs one query per check
(`sparkth/core/permissions/engine.py:102`). `batched_can()` and `get_accessible_scope_object_ids()` read the
grants once per call. Nothing remembers the answer, within one request or across requests. Many routes and
plugins are gated now, and the number keeps growing, so each gated request pays at least one extra database
round trip, plus one more for each further check. No measurement shows a bottleneck today. This change closes
the gap before it becomes one.

The decision record `docs/decisions/2026-12-14-plane-SPARKTH-23-a186f9-cache-user-grants-in-redis.md`
holds the design call. Follow it.

## Goals

1. A user's grants are read from the database at most once per request. They are read again across requests
   only when the cache entry is missing, expired or invalidated.
2. Access decisions stay exactly the same as today: every gate allows and refuses the same users.
3. A change made through Sparkth shows on the next check after its transaction commits. This covers assigning
   or revoking a role (user or group), joining or leaving a group, changing a role's permissions, and
   deleting a role, a group or an object's grants.
4. Any change, including one Sparkth cannot see, shows within a bounded, documented delay of
   `PERMISSION_CACHE_TTL` seconds (default 60).
5. If Redis is down or slow, checks keep working against the database, with a logged warning. Redis never
   allows or refuses anyone on its own.

## Non-goals

- Caching `has_role()`. Nothing gates a route with it today, so it keeps its database read.
- Caching the write-side or listing reads (role lists, assignment pages, group members, and so on).
- Caching users, sessions or anything outside permission grants.
- Per-user or per-role fine-grained invalidation. One global generation is enough, because grant writes are rare.
- Proving a speed-up with a benchmark. The ticket records a gap, not a measured regression.
- Changing the permission model, scope resolution, audit events or HTTP behaviour of any route.

## Anti-goals (a failure even if it "works")

- A revoked role, a removed group member or a permission taken off a role keeps authorizing past the stated
  delay.
- A Redis outage turns into 403s or 500s on gated routes.
- Stale entries leak between tests: the suite reuses user ids, and xdist workers can share a developer's
  Redis.
- The invalidation runs before the write commits. A concurrent check could then cache the old grants under
  the new generation.

## Design

### What is cached

- For one user: the set of `(permission name, scope name, scope object id or None)` triples. Each is a grant
  the user holds through an active assignment of their own, or an active assignment of a group they actively
  belong to. It covers every permission and every scope, unfiltered.
- One query loads it. It is the existing `_select_user_grants` union with the permission and scope filters
  dropped, or a sibling of it.
- `can`, `batched_can` and `get_accessible_scope_object_ids` all answer from this set in memory. They reuse
  the existing pure helpers `_check_permission_grant` and `_reduce_grant_rows`, filtered to the checked
  permission. Their signatures do not change.
  - For `get_accessible_scope_object_ids`, filter the set to the permission and to the scope names of
    `permission_scope.scope_chain(None)`, as today.
  - For `can` and `batched_can`, the result for each check must equal today's SQL result. That includes a
    check without a scope path on an object-bearing scope (any object, or an objectless ancestor), and a check
    with a path (a grant on the path's scope chain).
- Each function still raises `ValueError` for a path whose leaf names another scope, as it does today.

### Layers

1. **Per-request memo.** The grant set is kept on the `AsyncSession` (its `info` dict), keyed by user id.
   Further checks for that user in the same session reuse it with no Redis or database call. When the
   session writes grants (see below), the memo is cleared at once, so a check later in the same request sees
   the write.
2. **Redis entry.** Key `permissions:grants:<user_id>`. The value is JSON holding the generation token it was
   read under and the triples. It is stored with a TTL of `PERMISSION_CACHE_TTL` seconds.
3. **Generation token.** Key `permissions:generation` holds an opaque random string (such as a uuid4 hex)
   and has no expiry. Read the token and the user's entry in one round trip (MGET). An entry is a hit only
   when its token equals the current one.
   - On a miss, the token read before the database query is the one stored with the new entry. This is what
     makes a write that commits mid-read harmless.
   - If the generation key is missing, create it with SET NX and a new token, then read it again (or use the
     token that won). Do not cache under a missing generation.

### Invalidation

- Each function that writes the grant-relevant tables marks the session (a flag in `session.info`). It also
  clears the per-request memo. The tables are `RoleAssignment`, `GroupRoleAssignment`, `GroupMembership` and
  `RolePermission`, plus deleting a `Role` or a `Group`. The functions, all in `sparkth/core/permissions/`:
  - `grants.py`: `_create_bulk_role_assignments`, covering `assign_role_to_users`, `assign_role_to_user` and
    `assign_default_roles`; `revoke_role`; `delete_grants_at_object`.
  - `groups.py`: `add_group_member`, `remove_group_member`, `assign_role_to_groups` / `assign_role_to_group`
    (through `_create_bulk_group_role_assignments`), `revoke_role_from_group`, `delete_group`.
  - `roles.py`: `update_role_permissions` (`_grant_permissions` / `_revoke_permissions`), `delete_role`,
    and `create_role` when it grants permissions (harmless, kept for uniformity).

  The planner confirms this list against the code. Any other writer found must be marked too.
- After a marked session commits, the generation is replaced with a new random token. A rollback clears the
  mark without replacing anything.
- The suggested mechanism is SQLAlchemy `after_commit` / `after_rollback` listeners on the sync session. The
  async Redis write is scheduled from the listener as a task, with a strong reference held until it finishes.
  The planner may choose another mechanism, provided that:
  - the token is replaced only after the commit succeeds;
  - a failure to replace it is logged at `warning` and never fails the request;
  - tests can wait for the replacement deterministically, for example through a helper that awaits pending
    replacement tasks.
- Writes made outside Sparkth's services (migrations, SQL by hand) are not invalidated. The TTL bounds them.

### Failure handling

- Catch `redis.exceptions.RedisError` (connection, timeout, command) and `json.JSONDecodeError` or a
  malformed payload. Log a warning naming the operation and the user id, then fall back to the database read.
  Never use a bare `except Exception`. An entry that will not parse counts as a miss.
- `CacheService` today can raise from `connect()` without catching it, and it has no multi-get. Add what is
  needed, such as a `get_many` (MGET) method. Each method has a docstring. A Redis error must never escape
  into a permission check.

### Configuration

- New setting `PERMISSION_CACHE_TTL: int` in `sparkth/core/config.py`, default `60`. `0` turns off both the
  Redis cache and the per-request memo, so every check reads the database as today.
- Add it to `.env` with a comment (non-sensitive), and to `docs/reference/configuration.md`.
- The test environment in `sparkth/lib/testing.py` sets `PERMISSION_CACHE_TTL=0` with
  `os.environ.setdefault`, so the existing suite runs uncached and needs no changes. Cache tests turn it on
  per test, by monkeypatching the settings value, together with the `fake_redis` fixture.
- Extend `FakeRedis` in `sparkth/lib/testing.py` with `mget` and whatever else the cache module calls.

### Where the code lives

- New module `sparkth/core/permissions/cache.py`. It holds the grant-set load, the memo, the Redis
  entry/generation logic and the session marking. Functions are module-level (no class unless state demands
  one), with `get_` names for getters, per the development guidelines.
- `sparkth/core/permissions/engine.py`: `can`, `batched_can` and `get_accessible_scope_object_ids` read
  through the cache. Remove the `ponytail` comment in `batched_can` if it no longer applies. Update the module
  and function docstrings: they currently say each call reads the grants.
- `sparkth/core/permissions/{grants,groups,roles}.py`: mark the session in each write function.
- `sparkth/core/cache.py`: the additions above.
- `sparkth/lib/permissions`: no new public symbol is needed. If tests or plugins need to wait for
  invalidation or clear the cache, expose that through `sparkth/lib` (testing helpers in
  `sparkth/lib/testing.py`), never by importing `sparkth.core.*` from a plugin.

## Acceptance criteria

Tests come first (TDD). They live in `tests/permissions/` (such as `test_grant_cache.py`), plus
`tests/core/` for any `CacheService` additions.

1. **Same decisions.** With the cache on (`fake_redis`, TTL 60), the existing semantics hold for each of
   these. Parametrize over the existing cases, or rerun the key cases of `test_batched_can.py`,
   `test_accessible_scope_object_ids.py` and `test_group_resolution.py` with the cache on.
   - own grants, group grants, grants at an ancestor object, grants at an objectless ancestor;
   - a check without a path on an object-bearing scope;
   - a path whose leaf names another scope (`ValueError`);
   - revoked assignments and inactive memberships, which grant nothing.
2. **One read per request.** Several `can` / `batched_can` / `get_accessible_scope_object_ids` calls for one
   user on one session run the grant query once. With a warm Redis entry and a new session, they run it zero
   times. Assert this by counting statements (such as a `before_cursor_execute` listener) or by spying on the
   loader.
3. **Role assigned or revoked.** User allowed, then the role revoked through `revoke_role` and committed: the
   next check on a new session is refused. The reverse holds for `assign_role_to_user`. The same holds for
   group role assignment and revocation.
4. **Group membership.** `add_group_member` / `remove_group_member` plus commit: the member's next check
   follows the change.
5. **Role permissions changed.** `update_role_permissions` removes a permission: every holder is refused on
   their next check, both direct holders and holders through a group. Adding a permission grants it.
6. **Deletions.** `delete_role`, `delete_group` and `delete_grants_at_object` plus commit: the affected users'
   next check follows the change.
7. **Same-request write.** A write followed by a check on the same session, before commit, sees the write.
8. **Rollback.** A marked session that rolls back leaves the generation unchanged.
9. **TTL bound.** An entry is written with `ex=PERMISSION_CACHE_TTL` (asserted through `FakeRedis.ttls`).
   A grant row changed directly in the database (no service call) is still served from the cache until the
   entry expires; this documents the bound.
10. **Stale generation.** An entry stored under an old token is ignored and rewritten.
11. **Redis down.** With a Redis client whose every command raises `RedisConnectionError`, checks still return
    the right answer from the database and log a warning. No exception reaches the caller.
12. **Disabled.** With `PERMISSION_CACHE_TTL=0`, there is no Redis call and no memo, and every call queries the
    database.
13. **Gated routes unchanged.** The existing route-gate suites (`tests/permissions/test_dependency.py`,
    `tests/core/test_plugin_route_gates.py`, plugin route tests) pass unchanged.
14. `make test.backend.pytest` passes, and `mypy --strict` and the linters pass.

## Documentation

- `docs/guides/permissions.md`: a new short section, such as "How quickly changes take effect". It says:
  - grants are cached per user;
  - a change made through Sparkth (API, CLI) takes effect on the next request after it commits;
  - any other change (a migration, SQL by hand, or a Redis hiccup during the change) takes effect within
    `PERMISSION_CACHE_TTL` seconds, 60 by default;
  - `0` turns caching off.

  Add a line to "Extending the permission system": new code that writes grant tables must mark the session.
- `docs/reference/configuration.md` and `.env`: `PERMISSION_CACHE_TTL`.
- Docstrings in `engine.py`, the new `cache.py` and the touched write functions describe current behaviour.
  Per CLAUDE.md, they name no other modules or functions. Lines stay under 120 characters.

## Affected areas

- `sparkth/core/permissions/engine.py`, the new `sparkth/core/permissions/cache.py`, and
  `sparkth/core/permissions/grants.py`, `groups.py`, `roles.py`
- `sparkth/core/cache.py`, `sparkth/core/config.py`
- `sparkth/lib/testing.py` (test env default, `FakeRedis`, any wait/clear helper)
- `.env`, `docs/guides/permissions.md`, `docs/reference/configuration.md`
- `tests/permissions/` (new tests), `tests/core/` (any `CacheService` tests)

## Left to the builder

- The exact mechanism that schedules the post-commit generation replacement, within the constraints above.
- The JSON layout of an entry, and whether the triples are stored as lists or objects.
- How statement counting is done in tests.

## Assumptions

- **TTL default of 60 s.** The ticket defers the delay to the permissions guide, which states none today.
  I chose 60 s as the worst-case bound. Explicit invalidation makes normal changes immediate.
- **Explicit invalidation plus a TTL**, not a TTL alone. A TTL alone would make revocations lag by up to a
  minute in the normal case, which is weak for a security control.
- **One global generation**, not per-user keys. A role-permission edit or a group-role change touches users
  the writer cannot cheaply list, and grant writes are rare.
- **Generation replaced after commit.** This needs a commit hook because the write functions flush in the
  caller's transaction and routes commit. Replacing it before commit leaves a race.
- **Random token instead of INCR.** It survives eviction of the generation key without colliding with old
  entries, and `FakeRedis` already supports `set(..., nx=True)`.
- **The whole grant set is cached per user** (every permission and scope), not one entry per check. One
  entry answers every check shape. I assume a user's grant count stays modest (hundreds, not hundreds of
  thousands), so no size cap is specified.
- **Fail open to the database**, not to "deny", when Redis fails. The database answer is the authoritative
  one, so availability is kept without loosening security.
- **`has_role` is out of scope.** It gates no route today.
- **The per-request memo lives in `session.info`.** The session is per request (`get_async_session`), and
  the memo is cleared by the same marking that invalidates Redis.
- **Tests run with the cache off by default** (`PERMISSION_CACHE_TTL=0` in `sparkth/lib/testing.py`). Many
  tests insert grant rows directly, reuse user ids and may share a developer's Redis across xdist workers.
- **Soft-deleted or deactivated users** need no invalidation. Authentication already rejects them before any
  check runs.
- **Only `sparkth/core/permissions/` writes the grant tables.** A search of `sparkth/` for the models found
  writers only there (API routes call these services). The planner re-checks this.
- **Plugins need no change.** They call `sparkth.lib.permissions` functions whose signatures stay the same.
- **`PERMISSION_CACHE_TTL` is not sensitive.** It goes in `.env` with a comment, not in `.env.local`.

## CLAUDE.md files to update

None. No module CLAUDE.md file exists, and the change needs none. The root `/workspace/CLAUDE.md` needs no
change: it points to `.env` and the permissions guide, which are updated.
