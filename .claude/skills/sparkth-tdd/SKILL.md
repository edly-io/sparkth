---
name: sparkth-tdd
description: Use when implementing a feature, fixing a bug or writing a test in Sparkth. This is a complete guide for test-driven development, writing the test before the code, and for what a test should and should not check.
---

# Test-Driven Development
ALWAYS follow test-driven development (TDD). Write the test before the implementation, with no exceptions.

This applies to every new feature, endpoint, service method, utility and plugin tool.

## i. The Workflow

### a. New Code
1. Write a test for the behaviour you are about to add.
2. Run the test and verify that it fails.
3. Write the implementation that makes the test pass.

NEVER write implementation code before a corresponding failing test exists.

### b. Bug Fixes
1. Write a test that reproduces the bug.
2. Run the test and verify that it fails.
3. Fix the bug, and verify that the test passes.

## ii. What a Test Checks
Test behaviour, not types.

- NEVER write a test based on a regex to check functionality or behaviour.
- NEVER assert `issubclass(...)`, `isinstance(X, type)` or `callable(X)` on a symbol. `mypy --strict` already checks
  it, and the test breaks when a class moves.
- Keep `isinstance` on a value the code produced, when its runtime type is the behaviour under test.
- When a hierarchy drives runtime behaviour, test the outcome. For a `register_exception_handler` mapping on a
  base class, or an `except` on a parent class, raise the subclass and assert the status or the catch.

## iii. What not to Test
Do not write tests for one-time data migrations, such as renames, backfills and rewriting stored values.

- They run once per environment, so a test only re-checks finished work on every CI run.
- Verify them by hand against a seeded database.
- Say how you verified them in the "How to Test" section of the pull request.

## Examples

### a. Examples of Good Tests
1. A test that checks the outcome of an exception hierarchy:
```python
async def test_missing_foo_returns_not_found(client: AsyncClient, current_user: User) -> None:
    response = await client.get("/api/v1/foos/999")

    assert response.status_code == 404
```
2. An `isinstance` check on a value the code produced, where the runtime type is the behaviour:
```python
def test_parse_foo_returns_a_bar_for_a_bar_payload() -> None:
    foo = parse_foo({"kind": "bar"})

    assert isinstance(foo, Bar)
```

### b. Examples of Bad Tests
1. A test that checks a type, which `mypy --strict` already does:
```python
def test_foo_not_found_is_an_exception() -> None:
    assert issubclass(FooNotFound, Exception)
```
2. A test that only checks that a symbol can be called:
```python
def test_get_foo_is_callable() -> None:
    assert callable(get_foo)
```
3. A test for a one-time data migration:
```python
async def test_backfill_sets_the_foo_kind(session: AsyncSession) -> None:
    await backfill_foo_kind(session)

    assert (await get_foo(1, session)).kind == "bar"
```
