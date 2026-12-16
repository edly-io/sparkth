# Sparkth

AI-first, open-source learning platform by Edly. Provides a unified framework for course generation with integrated AI capabilities exposed via a Model Context Protocol (MCP) server.

Useful URLs:

- REST API: `/api/`
- MCP server: `/ai/mcp`
- Docs: `/docs`

## Key Directories

The package has three tiers: `core/` (shared internals plugins depend on), `lib/`
(the façade to core — the only surface plugins import from, stays outside `core/`),
and `plugins/` (the built-in plugins).

## Public Library (`sparkth/lib/`)

`sparkth/lib/` is the curated, stable API that application code **and plugins** import
from, instead of reaching into `sparkth.core.*` (or other internal packages) directly
— every internal symbol a plugin imports becomes an implicit public API and blocks
refactoring (see issue #379). When a core capability is needed beyond `sparkth/core`,
expose it through `sparkth/lib` and import it from there, never from `sparkth.core.*`,
`sparkth.llm.*`, or `sparkth.rag.*`.

The module-by-module reference is generated from the docstrings — build it with
`make docs` (see the [Python API reference](docs/reference/lib.md)). Do not maintain an
API listing here or in the README; keep the docstrings authoritative.

## Essential Commands

Run `make help` for the full, self-documenting target list.

## Environment Setup

`.env` is committed with working dev defaults (localhost-first: it points at the backing services published by `docker-compose.yml`). For sensitive credentials (Google OAuth, Slack) and local overrides, create a `.env.local` file (git-ignored) — it takes precedence over `.env` and is read by both the native backend and `docker compose`. See the production checklist at the top of `.env` for values that must change before deploying.

**`.env` is the source of truth for the full, current list of variables and their dev
defaults** — it carries a comment on every variable, so read it there rather than
duplicating the list here.

CI uses `DATABASE_URL=sqlite+aiosqlite:///./test.db`. Tests always run against SQLite.

### Adding a new environment variable

**`.env` is always the source of truth.** It must have complete, up-to-date information about every variable the application needs.

- **Non-sensitive variable** — add it to `.env` with an appropriate dev default value.
- **Sensitive variable** (API keys, OAuth secrets, passwords) — add it to the user's `.env.local` (git-ignored), but add a reference to it in the `# !! MUST change in production !!` comment block at the top of `.env` so developers know it exists and where to set it.

Never add a variable only to `.env.local` without a corresponding reference in `.env`.

## Development Guidelines

**Follow the [development guidelines](.claude/docs/development-guidelines.md) strictly in all code.**
They cover functions, naming, classes, imports and exports, database access and routes. The line below
imports them into every session.
Include them in the instructions of every subagent that writes code.

@.claude/docs/development-guidelines.md

## Development Workflow: Test-Driven Development (TDD)

**Always follow TDD. Write tests before implementation — no exceptions.**

Applies to every new feature, endpoint, service method, utility, and plugin tool. Place each new
test by the [Test Layout](#test-layout) rules below.

> Never write implementation code before a corresponding failing test exists.

For bug fixes: write a test that reproduces the bug first, verify it fails, then fix.

Don't write tests for one-time data migrations (renames, backfills, rewriting stored values). They run once per
environment, so a test only re-checks finished work on every CI run. Verify them by hand against a seeded database
and say how in the PR's How to Test.

Test behaviour, not types. Never assert `issubclass(...)`, `isinstance(X, type)` or `callable(X)`
on a symbol: `mypy --strict` already checks it, and the test breaks when a class moves. Keep
`isinstance` on a value the code produced when its runtime type is the behaviour under test. When
a hierarchy drives runtime behaviour (a base-class `register_exception_handler` mapping, an
`except` on a parent class), test the outcome: raise the subclass and assert the status or the catch.

## Documentation Hygiene

**Always update documentation alongside every code change — no exceptions.**

Documentation includes:

- **Docstrings** — module, class, and function docstrings must reflect current behaviour.
  A docstring never names other modules, functions or classes, so it cannot go stale when they change.
  It may name the exceptions its own code raises.
  If a function no longer does what its docstring says, update the docstring in the same commit.
  Describe what the code does now — not its history, versioning policy, or why an earlier design changed.
- **TypeScript doc comments** — document an exported function, component, hook, type or constant with a
  `/** … */` JSDoc block above its declaration, never a `//` comment. Keep `//` for notes inside a body.
- **Inline comments** — remove or update comments that describe logic that has changed. Never leave comments that contradict the code.
- **Markdown files** — `CLAUDE.md`, `README.md`, plugin guides, and any other `.md` files must be updated when commands, architecture, configuration, or behaviour they describe changes.
  Keep every line you write or edit under 120 characters; wrap prose across lines, and never
  break inside inline code. Tables, URLs and code blocks are exempt.

The rule applies to both new work and incidental changes. If you touch a file and notice a stale docstring or comment nearby, fix it in the same commit.

**Permission system → docs.** Whenever you change the permission system — declare or remove a permission or scope kind (via `Permission.create()` / `PermissionScope.create()`, which feed the `PERMISSIONS` / `PERMISSION_SCOPES` hooks), add or remove a role, or change how scopes, the lookup helpers, or assignments behave — update the permissions guide [`docs/guides/permissions.md`](docs/guides/permissions.md) in the same PR (the class/function detail comes from the docstrings, rendered by `make docs`). The shipped scopes/roles tables and the extension guide must stay accurate so the docs grow with the codebase and are reviewed alongside the change.

### Test Layout

Tests live next to the code they own, so each plugin stays a self-contained, portable unit (plugins are expected to move into their own repositories eventually). Place a new test by what it covers:

- **Plugin** → `sparkth/plugins/<plugin>/tests/test_*.py` (canvas, compose, googledrive, moodle, openedx, pxc, slack)
- **Core / cross-cutting** → `tests/<module>/test_*.py` mirroring `sparkth/<module>/` (api, core, llm, permissions, rag, services)

  RAG is core, so RAG tests live at `tests/rag/` (not co-located under `sparkth/rag/`); the
  RAG MCP tooling under `sparkth/rag/mcp/` is mirrored by `tests/rag/mcp/`.

**Frontend (Next.js) core tests are the exception to "next to the code."** Core and `app/` tests live in two
directories named for what they hold; a plugin's tests live inside the plugin, like the backend's:

- **Plugin** → `frontend/plugins/<plugin>/tests/`, mirroring the plugin's `src/`
  (`plugins/compose/src/hooks/useChatStream.ts` → `plugins/compose/tests/hooks/useChatStream.test.tsx`), with
  Playwright specs in `frontend/plugins/<plugin>/tests/e2e/`. Both runners collect them (`include` in
  `frontend/vitest.config.ts`, `testMatch` in `frontend/playwright.config.ts`). A plugin test takes its helpers
  from `@/lib/testing/` (`renderWithIntl`, `IntlTestProvider`, `mockFetch`, `sentRequest`), never from
  `frontend/tests/` or `@/core`.
  - A browser script that the plugin's backend half serves from `sparkth/plugins/<plugin>/static/` is
    tested in `frontend/plugins/<plugin>/tests/static/`: `sparkth/plugins/pxc/static/sparkth-pxc.js` →
    `frontend/plugins/pxc/tests/static/sparkth-pxc.test.ts`. Such a test imports the script as
    `@/../<repo path>`.
- **Unit (vitest)** → [`frontend/tests/`](frontend/tests/), a single central mirror of the source
  file's path: `core/components/ui/Input.tsx` →
  `frontend/tests/core/components/ui/Input.test.tsx`, and the `lib` suite sits under
  `frontend/tests/lib/` (e.g. `lib/slots.ts` → `frontend/tests/lib/slots.test.ts`). The mirror is
  enforced by the `include` in `frontend/vitest.config.ts` — a unit test placed outside it or a plugin's
  `tests/` is silently never run.
  - A browser script that lives outside `frontend/` and is not served from a backend plugin's
    `static/` folder mirrors its repo path under `frontend/tests/`:
    `third_party_plugins/openedx/xblock/sparkth_pxc/resize.js` →
    `frontend/tests/third_party_plugins/openedx/xblock/sparkth_pxc/resize.test.ts`. Such a test
    imports the script as `@/../<repo path>`.
- **E2E (Playwright)** → [`frontend/e2e-tests/`](frontend/e2e-tests/), matched by `testMatch` in
  `frontend/playwright.config.ts`, outside the vitest `include` above, and run with
  `make test.e2e`.

Always import the code under test via the `@/` alias, never a relative path — the mirror makes
relative paths point at the wrong place. The only correct relative imports inside
`frontend/tests/` are to helpers that live in the mirror beside their callers (e.g.
`./test-utils`). Any other helper under `frontend/tests/` is imported through the alias, never with `../`:
`@/tests/intl`, not `../../intl`.

How the suite is wired:

- Discovery is plain `pytest` recursion from the repo root — any new `…/tests/` directory is picked up automatically. **Do not add `testpaths` to `pyproject.toml`**: it risks silently dropping a test dir.
- Shared fixtures (`session`, `client`, `current_user`, `audit_events`, `analytics_session`, …) and the generic test environment live in [`sparkth/lib/testing.py`](sparkth/lib/testing.py), registered globally as a pytest plugin by the root [`conftest.py`](conftest.py) (`pytest_plugins = ["sparkth.lib.testing"]`). No per-conftest fixture imports are needed — just use the fixtures by name.
- The three required-and-defaultless `Settings` fields (`DATABASE_URL`, `SECRET_KEY`, `ENCRYPTION_KEY`) are set by `sparkth/lib/testing.py`; tests must not redefine them. Plugin-specific test env (e.g. `SLACK_*`) belongs in that plugin's own conftest.
- A file named `tests.py` inside a package is **not** collected — pytest only collects `test_*.py`.
- `make test.backend.pytest` spreads the suite over every core with `pytest-xdist` (`-n auto`); pass
  `ARGS=-n0` for one process. Each worker collects the suite itself, so a parametrize value or id must be
  the same on every run: build none from `uuid7()`, `random` or the clock, or every worker fails with
  "Different tests were collected". A session-scoped fixture runs once per worker.

**TimescaleDB test lane.** The suite runs on in-memory SQLite by default. Tests that need a
real PostgreSQL/TimescaleDB — those exercising continuous aggregates, whose SQL (built by `read_rollup`)
and DDL (the analytics migrations) SQLite cannot represent — carry the `pg` marker (applied
module-wide via `pytestmark = pytest.mark.pg`) and live under
[`tests/analytics/pg/`](tests/analytics/pg/). They **skip** unless
`ANALYTICS_TEST_PG_URL` points at a real instance, so a plain `pytest` and the default CI job
stay green with no extra infrastructure. Run them with `make test.backend.analytics` (it starts the backing
services, which provide the Postgres/Timescale instance) or in the `analytics-timescale`
CI job (runs on every non-draft PR). The pg fixtures apply the analytics migrations to
the target DB (so the aggregate exists and the migration DDL is exercised) and reset state via
truncate + full refresh between tests — continuous aggregates can't use transaction-rollback
isolation because `refresh_continuous_aggregate` cannot run inside a transaction. After
migrating they pause the aggregates' refresh policies (whose first run would otherwise overlap a
test's refresh and fail it with `LockNotAvailableError`), so the tests are the only refresher.

**PXC sandbox lane.** Tests that compile or run a PXC sandbox carry the `wasm` marker. They need the built
sample activity and its toolchain, so they skip on a clean checkout. Run them with `make test.backend.wasm` (it
builds the sample first). In CI they run in the `pxc-sandbox` job, in parallel with the backend job, which runs
everything else with `-m "not wasm"`.

**Schema drift lane.** The SQLite suite builds its schema from the models, so it cannot see a model that disagrees
with the migrations on PostgreSQL, such as a native enum over a `varchar` column, or an enum value the database
type lacks. `make test.backend.schema-drift` migrates two fresh scratch databases, `sparkth_schema_check` and
`sparkth_analytics_schema_check`, on the running compose `db` service and runs `alembic check` on each lineage.
Start the service with `make services.up` first: the target never starts containers. The scratch databases stay
after a run for inspection, and the next run replaces them. A failure means a model change has no matching
migration, or a migration does not match its model: add a new migration (see the
[`database-migrations`](.claude/skills/database-migrations/SKILL.md) skill). In CI the lane runs in the
`schema-drift` job on every non-draft PR.

## Naming

Name a function with a verb. A function that gets or fetches a value starts with `get_`
(`get_step_results`, not `step_results`), and one that may find nothing and returns `None` is named
`get_<thing>_or_none`.

## Database Migrations

**Never edit an existing migration file. No exceptions.**

Any schema change — add column, drop column, rename, alter type, add index — requires a new Alembic migration file.

Editing an existing migration breaks environments that have already applied it, causing irreproducible state across dev, staging, and production.

Apply all pending migrations (both lineages, then the continuous-aggregate backfill) with:
```bash
make migrations
```

For everything else — generating a migration, the two independent app/analytics lineages, the
continuous-aggregate backfill, and resolving split heads — use the
[`database-migrations`](.claude/skills/database-migrations/SKILL.md) skill.

## Exception Handling

**Never use bare `except Exception` blocks. Always catch specific exception types.**

This rule applies to all layers: API endpoints, services, plugins, MCP tools, and utilities.

### Rules

1. **Catch only what you expect.** Name the exact exception(s) a call can raise.
2. **Always log the exception** with enough context to diagnose the failure (module, operation, relevant IDs).
3. **Re-raise or not — developer's call.** If the caller can recover or needs to know, re-raise (the original or a domain-specific exception). If the error is fully handled at this level, swallowing is acceptable — but the log entry is still mandatory.
4. **Never silence exceptions silently.** A bare `except` or `except Exception` with no log is always wrong.

### Choosing whether to re-raise

| Situation | Recommendation |
|---|---|
| Error is fatal to the current request/operation | Re-raise (original or domain exception) |
| Error is non-fatal and a fallback exists | Swallow — but log at `warning` or `error` level |
| Unsure | Re-raise — it's always safer to surface than to hide |

### Domain exceptions → HTTP responses (REST routes)

REST routes must not repeat `try/except → raise HTTPException(...)` for every domain error.
HTTP status decisions live in one API-layer mapping, not scattered through business-logic
routes.

1. **Raise HTTP-agnostic domain exceptions.** Services, engines, and plugins raise plain
   `Exception` subclasses (e.g. `RoleNotFound`); a domain exception never carries an HTTP
   status. HTTP is strictly an API-layer concern.

2. **Register the type → status mapping once**, with
   `register_exception_handler(ExcClass, status_code)` from
   [`sparkth.lib.exceptions.handlers`](sparkth/lib/exceptions/handlers.py) — core registers at
   import, a plugin from its `__init__`. `assemble_app` wires the registry onto the app at
   startup, and Starlette dispatches by walking the raised exception's `__mro__`, so a mapping
   on a base class also covers its subclasses. The route just raises the exception; the
   framework renders it as `{"detail": str(exc)}` with the mapped status.

3. **Design exceptions so the mapping is 1-to-1.** Each exception class must mean exactly one
   thing, so it maps unambiguously to a single status (`RoleNotFound` → 404,
   `RoleAlreadyExists` → 409, `RoleIsBuiltin` → 409). If one failure would need different statuses
   in different places, split it into distinct per-cause classes — do not overload one class.

4. **`try/except` in a route is the exception, not the rule.** Reach for it only when the
   response is genuinely context-dependent — the *same* domain exception must become a
   *different* HTTP status, or a body in a different format (such as an HTML page a person reads
   instead of the registry's JSON), depending on the calling route. Then catch the specific type
   locally and translate it at the route boundary (catch-and-translate) into an `HTTPException`
   or the response that route answers with, still following the Rules above (log with context).
   A type that always maps to the same status and the same JSON body must go through the
   registry, never an inline `try/except`.

5. **Let boundary validation reject malformed input.** Typed path/query params and request
   models turn bad input into a `422` before it reaches domain logic — do not hand-validate it
   in the route.

## Commit Messages and Pull Requests

Commit message and PR-description conventions live in the
[`sparkth-project-management`](.claude/skills/sparkth-project-management/SKILL.md)
skill — follow it whenever creating or editing a GitHub issue, posting a proposed solution,
opening a pull request, or committing LLM-generated code. Conventional Commits are enforced by
[`commitlint`](.github/workflows/commitlint.yml) on every PR. Never commit directly to `main`.

Before creating a pull request, review the branch's changes with the
[`sparkth-code-review`](.claude/skills/sparkth-code-review/SKILL.md) skill and address its findings first.
Then run `make test with-coverage=1` and record the backend and frontend line coverage in the PR's
Test Coverage section (see the [test coverage guide](docs/guides/test-coverage.md)).

## Additional Documentation

| Topic | File |
|---|---|
| Development guidelines (functions, naming, classes, imports, DB access, routes) | [.claude/docs/development-guidelines.md](.claude/docs/development-guidelines.md) |
| Architectural patterns & design decisions | [.claude/docs/architectural_patterns.md](.claude/docs/architectural_patterns.md) |
| Backend plugin development guide | [docs/guides/plugins.md](docs/guides/plugins.md) |
| Writing prompts (format, section order, limits) | [docs/guides/prompts.md](docs/guides/prompts.md) |
| Writing prompts (agent workflow) | [.claude/skills/prompt-files/SKILL.md](.claude/skills/prompt-files/SKILL.md) |
| Frontend plugin development guide | [docs/guides/frontend-plugins.md](docs/guides/frontend-plugins.md) |
| Permissions guide | [docs/guides/permissions.md](docs/guides/permissions.md) |
| Permissions: proposing them (agent workflow) | [.claude/skills/permissions/SKILL.md](.claude/skills/permissions/SKILL.md) |
| Translations guide (backend gettext, frontend next-intl, marking, catalogs) | [docs/guides/translations.md](docs/guides/translations.md) |
| Test coverage (measuring it, baseline) | [docs/guides/test-coverage.md](docs/guides/test-coverage.md) |
| Configuration guide (setup) | [docs/guides/configuration.md](docs/guides/configuration.md) |
| Configuration reference (variables) | [docs/reference/configuration.md](docs/reference/configuration.md) |
| User management guide | [docs/guides/user-management.md](docs/guides/user-management.md) |
| GitHub project management (issues, PRs, LLM notices) | [.claude/skills/sparkth-project-management/SKILL.md](.claude/skills/sparkth-project-management/SKILL.md) |
| Database migrations (Alembic, split heads, backfill) | [.claude/skills/database-migrations/SKILL.md](.claude/skills/database-migrations/SKILL.md) |
| Analytics events (what to record, which seam, payload safety) | [docs/guides/analytics-events.md](docs/guides/analytics-events.md) |
| Analytics events: proposing them (agent workflow) | [.claude/skills/analytics-events/SKILL.md](.claude/skills/analytics-events/SKILL.md) |
| Audit events (what to record, snapshot safety, transaction, fail-closed) | [docs/guides/audit-events.md](docs/guides/audit-events.md) |
| Audit events: proposing them (agent workflow) | [.claude/skills/audit-events/SKILL.md](.claude/skills/audit-events/SKILL.md) |
| Code review (Sparkth review rubric and real review examples) | [.claude/skills/sparkth-code-review/SKILL.md](.claude/skills/sparkth-code-review/SKILL.md) |
| Writing docstrings, comments and docs (plain language, conventions, examples) | [.claude/skills/documentation/SKILL.md](.claude/skills/documentation/SKILL.md) |
