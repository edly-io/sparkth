VERDICT: REVISE

# Plan review: plane:SPARKTH-23 (permission grant cache)

Reviewed `/artifacts/spec.md` and `/artifacts/plan.md` against the code and the three decision records
`2026-12-14-plane-SPARKTH-23-a186f9-*`. The plan follows the decisions closely. One gap breaks a stated goal.

## Objections

1. A change made through the CLI is not invalidated: `asyncio.run` cancels the post-commit generation task.
   - `sparkth/cli/roles.py` (`_assign_role`, `_revoke_role`) and `sparkth/cli/groups.py` (`_add_member`,
     `_remove_member`, `_assign_role_to_group`, `_revoke_role_from_group`) each run one coroutine under
     `asyncio.run(...)`, which commits and then returns. The plan's `_on_after_commit` only schedules
     `_replace_generation()` with `create_task`. When the coroutine returns, `asyncio.run` cancels every
     pending task, so the token is usually never replaced. The `CancelledError` is not a `RedisError`, so
     nothing is logged either.
   - Result: `sparkth roles revoke ...` keeps authorizing the user from Redis for up to `PERMISSION_CACHE_TTL`
     seconds. That breaks spec goal 3 and the decision "immediate for changes made through Sparkth". It also
     makes the permissions-guide text in Task 3 Step 5 ("a change made through Sparkth (API, CLI) takes effect
     on the next request after it commits") false.
   - Fix: make the CLI commands that write grants await the pending replacements before their coroutine
     returns. For example, call `wait_for_generation_replacements()` after the commit, or once in a shared
     wrapper around those `asyncio.run` calls. The CLI imports only `sparkth.lib`, so expose the helper through
     `sparkth/lib` (such as `sparkth.lib.permissions`) and document it there. Do not import
     `sparkth.core.permissions.cache` from `sparkth/cli`. Add a failing test first, for example a CLI test with
     `grant_cache` on, showing that the generation changes after `_revoke_role` returns. Add `sparkth/cli/` to
     the task's Files list.
   - Also check whether any other one-shot entry point writes grants and returns straight away. `sparkth/cli/users.py`
     `_create_user` calls `assign_default_roles`, which is harmless because a new user has no cache entry.
     Making it wait as well keeps the rule uniform.

## Checked and fine

- **Docs to update / CLAUDE.md.** The plan ends with `## Docs to update` listing `CLAUDE.md`, and Task 1
  Step 5 has the step that adds the test-default bullet. The root `CLAUDE.md` is the only CLAUDE.md in the
  repo (`rg --files -g CLAUDE.md`), so the list is complete.
- **Decisions.** The plan follows all three records:
  - global random generation, written after commit;
  - TTL bound, and `0` turns off both caches;
  - a marked session bypasses Redis, the mark is set before the first write, and a savepoint never clears it;
  - every Redis exchange runs inside `asyncio.timeout` through raising `get_many` / `store`;
  - one failed call ends the Redis exchange.
- **Writer list.** `rg` over `sparkth/` for the grant models and for `soft_delete` / `delete` / `insert`
  found writers only in `sparkth/core/permissions/{grants,groups,roles}.py`. These match the plan's table,
  including `_delete_role_dependents`, `_delete_group_dependents` and the `begin_nested` placements. The API
  routes in `sparkth/api/v1/permissions/routes/` write nothing directly.
- **`can` semantics.** The plan keeps today's rule (`(scope, object_id) in scope_chain(path)`) rather than the
  looser no-path rule of `_check_permission_grant`. That matches the SQL in `engine.py:102-125`. Computing
  `scope_chain` before the load keeps the `ValueError` with no query.
- **Shared Redis client.** Every caller uses `get_cache_service(settings.REDIS_URL, settings.REDIS_KEY_TTL)`, the
  same key the `fake_redis` fixture patches, so the `lru_cache(maxsize=1)` instance does not flip.
- **Test env default.** `os.environ.setdefault("PERMISSION_CACHE_TTL", "0")` wins over the committed `.env`.
  pydantic-settings ranks process env above `env_file`, and nothing exports `.env` into the test process.
- **Commit/transaction listener order.** `after_commit` fires before `after_transaction_end` for the root
  transaction, so `BYPASS_KEY` is set while `MARK_KEY` still exists. `AsyncSession.info` is the sync
  session's `info`.
- **Reused decision tests.** The imported `test_batched_can` / `test_group_resolution` /
  `test_accessible_scope_object_ids` cases all write grants before their first check. They use no
  module-local fixtures, only module-level helpers, which the imported function objects keep through their
  globals.

## Notes for the builder (not blocking)

- Ruff will flag the test functions imported by name in `test_cached_decisions.py` as unused imports (F401).
  Plan for that: a per-import `noqa: F401`, or reference them. Do not add `__all__`, per the guidelines.
- With TTL 0, `can` now loads the user's whole grant set instead of a `LIMIT 1` filtered query. That is fine,
  but keep the loader a single query, so `test_runs_one_query_for_many_checks` still holds.
- Some imported cases flush grant rows on an unmarked session and then check. With the cache on, they store
  that flushed state in the per-test `FakeRedis`. This is harmless in tests, and production writers always
  mark their session.
