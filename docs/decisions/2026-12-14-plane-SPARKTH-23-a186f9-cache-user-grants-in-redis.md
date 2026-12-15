# Cache each user's permission grants in Redis, invalidated by a generation token after commit

## Context

Every permission check (`can`, `batched_can`, `get_accessible_scope_object_ids`) ran a query over the user's
own and group role assignments, on every request. Grants change rarely and are read on nearly every request.
Grants change through many write paths: user and group role assignments, group membership, role permission
edits, role and group deletion, deleting an object's grants, and default roles for a new account. A change to
a role's permissions or a group's roles touches every holder or member, so it is hard to invalidate per user.

## Decision

- Cache the full set of a user's active grants as `(permission, scope, scope_object_id)` triples, from their
  own and their groups' assignments, in the shared Redis `CacheService`, one entry per user. All read checks
  are answered in memory from that set.
- Each entry stores the value of one global "permissions generation" token it was read under. The token is
  read before the database is. An entry whose token differs from the current one is a miss.
- Any write to the grant tables marks the session. After that session commits, the generation is replaced
  with a new random token, which invalidates every user's entry at once. A rollback drops the mark.
- Every entry also expires after `PERMISSION_CACHE_TTL` seconds (default 60). That is the most a change can
  take to show when invalidation misses: Redis failures, direct database edits, migrations.
- A request also keeps the grants it read in the session, so several checks in one request read once.
- Any Redis failure falls back to the database query. The cache never decides access on its own.
- `PERMISSION_CACHE_TTL=0` turns off both caches. The test suite runs with it off by default.

## Why

- A global generation is the only cheap invalidation that is correct for writes that touch many users
  (role permission edits, group role changes). Grant writes are rare, so dropping every entry costs little.
- Replacing the generation after commit, not before, closes the race where a concurrent read caches the
  pre-commit grants under the new generation.
- A random token, not a counter, cannot come back round to an old entry's value if Redis evicts the key.
- The TTL bounds staleness for every path invalidation cannot see.

## Consequences

- Any new code that writes `RoleAssignment`, `GroupRoleAssignment`, `GroupMembership` or `RolePermission`
  rows, or deletes a `Role` or `Group`, must mark the session so the generation is replaced after commit.
- The permissions guide states the delay: immediate for changes made through Sparkth, at most
  `PERMISSION_CACHE_TTL` seconds otherwise.
- `has_role` is not cached and still reads the database.
- Tests that exercise the cache must enable it explicitly and use the `fake_redis` fixture.

## Ticket

plane:SPARKTH-23

## Date

2026-12-14
