---
name: sparkth-handling-python-exceptions
description: Use when raising, catching or defining an exception in python code, or when a REST route must turn an error into an HTTP response. This is a complete guide for handling exceptions in Sparkth's backend.
---

# Exception Handling
- NEVER use a bare `except` or an `except Exception` block.
- ALWAYS catch specific exception types.

**NOTE:** The above rule applies to all layers: API endpoints, services, plugins, MCP tools and utilities.

## i. Catching Exceptions

### a. Rules
- Catch only what you expect. Name the exact exceptions a call can raise.
- ALWAYS log the exception with enough context to diagnose the failure. Log information such as the module, the 
operation and the relevant IDs.
- Re-raising is the developer's call. If the caller can recover or needs to know, re-raise the original or a
  domain exception. If the error is fully handled at this level, swallowing it is acceptable, but the log entry is
  still mandatory.
- NEVER silence an exception without a log entry.

### b. Choosing Whether to Re-raise

| Situation                                        | Recommendation                                        |
|--------------------------------------------------|-------------------------------------------------------|
| Error is fatal to the current request/operation  | Re-raise the original or a domain exception.          |
| Error is non-fatal and a fallback exists         | Swallow it, but log at `warning` or `error` level.    |
| Unsure                                           | Re-raise. It is always safer to surface than to hide. |

## ii. Domain Exceptions in REST Routes
- NEVER map domain errors to HTTP exceptions in REST API endpoints.
- HTTP error code decisions are meant to be handled in the API middleware not in API endpoint handlers.

### a. Raising Domain Exceptions
- Services, engines and plugins raise plain `Exception` subclasses e.g `RoleNotFound`.
- A domain exception NEVER carries an HTTP status. HTTP is strictly an API-layer concern.

### b. Registering the Status
- Register the domain exception (custom exception subclass) to HTTPS status code mapping once, using  
`sparkth.lib.exceptions.handlers::register_exception_handler(ExceptionClass, status_code)`.
- The route just raises the exception. The framework renders it as `{"detail": str(exc)}` with the mapped status.

### c. One Exception, One Status
Each exception class MUST mean exactly one thing, so it maps to a single status, e.g the exception `RoleNotFound` maps 
to HTTP status code 404, `RoleAlreadyExists` maps to 409, `RoleIsBuiltin` maps to 409, etc. If one failure needs 
different statuses in different places, split it into distinct per-cause classes. NEVER overload one class.

### d. `try/except` in a Route
A `try/except` in a route is the exception, not the rule. You need the developer's handoff before implementing it. Use 
it only when the response depends on the calling route:
- the same domain exception must become a different HTTP status, OR
- the body must be in a different format, such as an HTML page a person reads instead of the registry's JSON.

Then catch the specific type and translate it into an `HTTPException` or the route's  response. The rules for catching 
exceptions still apply, e.g log with context.

An exception that always maps to the same status and the same JSON body MUST go through the registry, NEVER an inline
`try/except`.

### e. Malformed Input
Let boundary validation reject malformed input. Typed path/query params and request models turn bad input into a
`422` before it reaches domain logic. Do not hand-validate it in the route.

## Examples

### a. Examples of Good Exception Handling
1. Catching a specific exception, logging it and re-raising a domain exception:
```python
try:
    response = await client.get(url)
except httpx.TimeoutException as exc:
    logger.error("foo sync: request to %s timed out for foo %s", url, foo_id)
    raise FooSyncFailed(foo_id) from exc
```
2. Swallowing a non-fatal error with a log entry, because a fallback exists:
```python
try:
    foo = await get_cached_foo(foo_id)
except CacheUnavailable:
    logger.warning("foo cache unavailable, reading foo %s from the database", foo_id)
    foo = await get_foo(foo_id, session)
```
3. A domain exception mapped once, and a route that just raises it:
```python
register_exception_handler(FooNotFound, status.HTTP_404_NOT_FOUND)


@router.get("/foos/{foo_id}")
async def get_foo(foo_id: int, session: AsyncSession = Depends(get_async_session)) -> Foo:
    foo = await get_foo_or_none(foo_id, session)
    if foo is None:
        raise FooNotFound(foo_id)

    return foo
```

### b. Examples of Bad Exception Handling
1. A bare `except Exception` that hides the error:
```python
try:
    foo = await get_cached_foo(foo_id)
except Exception:
    foo = None
```
2. A route that translates a domain exception inline, when the registry should map it:
```python
try:
    foo = await get_foo(foo_id, session)
except FooNotFound as exc:
    raise HTTPException(status_code=404, detail=str(exc))
```
3. A domain exception that carries an HTTP status:
```python
class FooNotFound(Exception):
    status_code = 404
```
