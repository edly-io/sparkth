# Sparkth Backend Tests

Tests for Sparkth's backend are written with pytest.

## 1. Tools

| Tool           | What it does                          | Run with                    |
|----------------|---------------------------------------|-----------------------------|
| `pytest`       | Runs the backend tests.               | `make test.backend.pytest`  |
| `pytest-xdist` | Spreads the suite over every core.    | Part of the command above.  |

`pytest` finds tests by recursing from the root of the repository. Any new `tests/` directory is picked up
automatically.

##### Important instructions:
- NEVER add `testpaths` to `pyproject.toml`. It risks silently dropping a test directory.
- ALWAYS name a test file `test_*.py`. A file named `tests.py` inside a package is not collected.

## 2. Layout
Tests for the backend core live in `tests/`. A plugin's tests MUST live inside the plugin, so the plugin is
self-contained.

### i. Core Tests
Tests for the backend core live in `tests/<module>/test_*.py`, mirroring `sparkth/<module>/`:

| Source directory      | Test directory     |
|-----------------------|--------------------|
| `sparkth/api/`        | `tests/api/`       |
| `sparkth/llm/`        | `tests/llm/`       |
| `sparkth/services/`   | `tests/services/`  |
| `sparkth/rag/`        | `tests/rag/`       |
| `sparkth/rag/mcp/`    | `tests/rag/mcp/`   |

**NOTE:** RAG is core, so RAG tests live in `tests/rag/`, not under `sparkth/rag/`.

### ii. Plugin Tests
Tests for a plugin live inside the plugin's directory `sparkth/plugins/<plugin>` under `tests/`, e.g
`sparkth/plugins/slack/tests/test_*.py`.

### iii. Test Lanes
Three lanes run outside the default SQLite suite:

| Lane         | Tests                                         | Run with                           |
|--------------|-----------------------------------------------|------------------------------------|
| TimescaleDB  | Tests with the `pg` marker.                   | `make test.backend.analytics`      |
| PXC sandbox  | Tests with the `wasm` marker.                 | `make test.backend.wasm`           |
| Schema drift | A check of the models against the migrations. | `make test.backend.schema-drift`   |

## 3. Fixtures and Environment
Shared fixtures live in `sparkth/lib/testing.py`, together with the generic test environment. The root `conftest.py`
registers the module as a pytest plugin, so every test can use the fixtures by name.

The following table explains the most used fixtures:

| Fixture             | What it provides                                                                              |
|---------------------|-----------------------------------------------------------------------------------------------|
| `session`           | Reading and writing the test database. It gives a session on the in-memory database.          |
| `analytics_session` | Reading and writing analytics data. It gives a session on the in-memory analytics database.   |
| `client`            | Calling the API. It gives an async HTTP client for the app.                                   |
| `current_user`      | Calling the API as a logged-in user. It creates a test user and logs them in on every route.  |
| `audit_events`      | Checking what was audited. It gives a function that fetches the audit rows the test caused.   |

##### Important instructions:
- NEVER import a shared fixture in a `conftest.py`. Use it by name.
- NEVER redefine `DATABASE_URL`, `SECRET_KEY` or `ENCRYPTION_KEY` in a test. `sparkth/lib/testing.py` sets them.
- A test environment variable that only one plugin needs, e.g `SLACK_*`, belongs in that plugin's own `conftest.py`.

## 4. Running in Parallel
`make test.backend.pytest` runs the suite with `-n auto`, one worker per core. Pass `ARGS=-n0` to run it in one
process.

##### Important instructions:
- A parametrize value or id MUST be the same on every run, because each worker collects the suite itself.
- NEVER build a parametrize value or id from `uuid7()`, `random` or the clock. Every worker fails with "Different
  tests were collected".
- A session-scoped fixture runs once per worker, not once per run.
