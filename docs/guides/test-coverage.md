# Test coverage

Test coverage shows which lines of code run during the tests. This page explains how to measure it for the backend and
the frontend, and how to read the result.

## Terminology

| Term                | Meaning                                                                                |
|---------------------|----------------------------------------------------------------------------------------|
| **Line coverage**   | The share of lines that ran during the tests. If 80 of 100 lines ran, it is 80%.       |
| **Missed line**     | A line that no test ran, such as an error case that nobody tested.                     |
| **Coverage report** | The list of files with the coverage and the missed lines of each one.                  |
| **Marker**          | A label on a test that needs something extra to run, such as `pg` for a real database. |

A covered line is a line that ran, not a line that is correct. Use the report to find code that has no tests.

## Measure coverage

Add `with-coverage=1` to a test command:

| To measure                   | Run                                         |
|------------------------------|---------------------------------------------|
| The backend and the frontend | `make test with-coverage=1`                 |
| The backend                  | `make test.backend.pytest with-coverage=1`  |
| The frontend                 | `make test.frontend.vitest with-coverage=1` |

`make test` also runs the linters and the type checks. The other two commands run only the tests, so they are faster.

### Measure one part

Add the path of the tests to run. A frontend path starts inside `frontend/`:

```bash
make test.backend.pytest tests/cli with-coverage=1
make test.frontend.vitest tests/lib/auth with-coverage=1
```

The report still lists every file, so read only the rows of the code you are working on. The total is low, because it
counts all the code that you did not test.

## Read the report

The backend report looks like this:

```text
Name                         Stmts   Miss  Cover   Missing
----------------------------------------------------------
sparkth/cli/groups.py           83      3    96%   43, 134-139
sparkth/cli/user_lookup.py      14      0   100%
```

In this example, no test runs line 43 or lines 134 to 139 of `groups.py`. The frontend report shows the same under
`% Lines` and `Uncovered Line #s`.

To see the missed lines marked in the code, open the report in a browser:

| Side     | How to create it                                                    | Open                           |
|----------|---------------------------------------------------------------------|--------------------------------|
| Backend  | `make test.backend.pytest with-coverage=1 ARGS="--cov-report=html"` | `htmlcov/index.html`           |
| Frontend | Created on every run with coverage                                  | `frontend/coverage/index.html` |

## What is measured

| Side     | Measured                                                            | Left out                                        |
|----------|---------------------------------------------------------------------|-------------------------------------------------|
| Backend  | Every file in `sparkth/`                                            | Tests and migrations                            |
| Frontend | Every file in `app/`, `core/`, `lib/` and `plugins/` of `frontend/` | Tests, test helpers and the generated API types |

A file that no test loads counts as 0%. The one exception is a frontend file that the tool cannot read: the run prints
`Excluding it from coverage` with its name, and does not count it.

The end-to-end tests (`make test.e2e`) and the Open edX XBlock tests (`make test.pxc.xblock`) are not measured.

Browser scripts outside `frontend/`, such as `sparkth/plugins/pxc/static/sparkth-pxc.js`, are not measured either. The
frontend tests run them, but the report does not list them.

### Include the tests that need extra setup

A normal backend run skips two groups of tests, so the code they test looks less covered than it is:

| Marker | What the tests need                         |
|--------|---------------------------------------------|
| `pg`   | A real TimescaleDB database, for analytics. |
| `wasm` | The built PXC sample activity.              |

To count them too, run each group and add its result to the same report:

```bash
uv run pytest --cov
make test.backend.analytics ARGS="--cov --cov-append"
make test.backend.wasm ARGS="--cov --cov-append --cov-report=term-missing"
```

The last command prints the report for all three. The `make` commands start the database and build the activity for
you.

## Where the settings live

| Path                        | What it holds                                                                    |
|-----------------------------|----------------------------------------------------------------------------------|
| `pyproject.toml`            | What the backend measures, under `[tool.coverage.run]`, and the list of markers. |
| `frontend/vitest.config.ts` | What the frontend measures, under `coverage`.                                    |
| `Makefile`                  | The test commands.                                                               |
