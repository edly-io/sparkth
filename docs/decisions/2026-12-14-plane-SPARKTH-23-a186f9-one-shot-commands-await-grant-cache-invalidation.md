# A one-shot command that writes grants awaits the grant cache invalidation before it returns

## Context

After a session that wrote grants commits, the permission grant cache replaces its global generation token from an
asyncio task that a SQLAlchemy `after_commit` listener schedules. In a long-running server the event loop keeps
running, so the task always finishes. A CLI command runs one coroutine under `asyncio.run(...)`, which cancels every
pending task when that coroutine returns. The commit is almost the last thing such a command does, so the
replacement task is usually cancelled before it reaches Redis, and the cancellation is not logged. A role revoked
through `sparkth roles revoke-role` would then keep authorizing from the cache for up to `PERMISSION_CACHE_TTL`
seconds.

## Decision

- `sparkth.lib.permissions` exposes `wait_for_grant_cache_invalidation()`. It awaits every generation replacement
  still pending on the running event loop, and returns at once when there is none or the cache is off.
- Every CLI coroutine that writes grants (`sparkth/cli/roles.py`, `sparkth/cli/groups.py`, and `_create_user` in
  `sparkth/cli/users.py`) awaits it as its last step, after its session has committed and closed.
- The CLI imports it from `sparkth.lib.permissions`, never from `sparkth.core.permissions.cache`.

## Why

- Spec goal 3 promises that a change made through Sparkth shows on the next check after it commits. The CLI is a
  way of making changes through Sparkth, and the permissions guide says so.
- Waiting at the end of the coroutine keeps the Typer wrappers unchanged and makes the behaviour testable by
  awaiting the coroutine directly, as the existing CLI tests do.
- The replacement already has its own Redis timeout and logs its failures, so waiting adds at most
  `PERMISSION_CACHE_REDIS_TIMEOUT` seconds to a command and can never fail it.

## Consequences

- Any new one-shot entry point (CLI command, script, job run under `asyncio.run`) that writes grant tables must
  await `wait_for_grant_cache_invalidation()` before its coroutine returns.
- `_create_user` waits too, though a new user has no cache entry, so the rule stays uniform.
- Code that runs inside the server's event loop (routes, lifespan, background tasks) needs no wait.

## Ticket

plane:SPARKTH-23

## Date

2026-12-14
