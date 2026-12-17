# Analytics TimescaleDB Tests
In production, Sparkth analytics read from TimescaleDB continuous aggregates. A continuous aggregate is a summary
table that TimescaleDB keeps up to date, e.g logins per day.

The backend suite for Sparkth runs on in-memory SQLite by default. SQLite has no continuous aggregates, so the default 
suite can only imitate them. 

The tests in this directory (`tests/analytics/pg/`) run the same analytics reads against a real TimescaleDB instance. 
They check that production gives the same answers as the SQLite suite. These tests need a real PostgreSQL/TimescaleDB 
instance, because they exercise continuous aggregates that SQLite cannot represent.

## ii. Writing a Test
- ALWAYS place a test that needs TimescaleDB in this directory.
- ALWAYS mark the whole module with the `pg` marker: `pytestmark = pytest.mark.pg`.

## iii. Running the Tests
- The tests skip unless `ANALYTICS_TEST_PG_URL` points at a real instance. A plain `pytest` run stays green
  without one.
- Run them with `make test.backend.analytics`. It starts the backing services first.
- In CI they run in the `analytics-timescale` job, on every non-draft PR.

## iv. Fixtures
The fixtures live in `tests/analytics/pg/conftest.py`. A test requests them by name:

| Fixture                | What it gives a test                                                           |
|------------------------|--------------------------------------------------------------------------------|
| `pg_analytics_session` | A session on the TimescaleDB analytics database, emptied before the test.      |
| `pg_refresh`           | A function that refreshes every continuous aggregate.                          |
| `pg_engine`            | The engine of the database, for a test that needs raw SQL.                     |

ALWAYS call `pg_refresh` after seeding events and before reading from a continuous aggregate.

Behind the scenes, the fixtures prepare the database for the tests:

| What the fixtures do                                   | Why                                                                                              |
|--------------------------------------------------------|--------------------------------------------------------------------------------------------------|
| Apply the analytics migrations to the target database. | The aggregates exist, and the migrations are tested too.                                         |
| Truncate and fully refresh between tests.              | A continuous aggregate cannot be refreshed inside a transaction, so a rollback cannot reset it.  |
| Pause the refresh policies of the aggregates.          | A policy run that overlaps a test's refresh fails the test with `LockNotAvailableError`.         |
