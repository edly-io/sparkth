# Bound every Redis call on the permission-check path by a short timeout, and give up after the first failure

## Context

The permission grant cache puts Redis on the path of every gated request: the first check of a request reads
the generation token and the user's entry from Redis before it falls back to the database. The shared
`CacheService` sets no socket timeout, so a Redis that stops answering, or a host that drops packets, would
block each check until the OS TCP timeout. Every gated route would hang. `CacheService`'s existing methods also
swallow `RedisError` and return `None` / `False`, so a caller cannot tell "Redis failed" from "the key is
missing". It would keep calling a dead Redis several times per check.

## Decision

- Each Redis exchange the permission cache makes (reading the entry, storing it, replacing the generation) runs
  inside `asyncio.timeout(PERMISSION_CACHE_REDIS_TIMEOUT)`. The setting is in seconds, default `0.25`.
- The permission cache calls only `CacheService` methods that raise `RedisError` instead of swallowing it
  (`get_many`, `store`). The existing swallowing methods keep their behaviour for their other callers.
- The permission cache catches `RedisError` and `TimeoutError`, logs one warning naming the operation and the
  user id, and stops using Redis for that check: it reads the database and does not try to store the result.
  A failing Redis costs one Redis call per first check of a request, never more.

## Why

- A check must answer within a known bound whatever state Redis is in. The database answer is authoritative,
  so giving up on Redis early never loosens security.
- A short client-side timeout around the whole exchange covers the connect, the send and the reply in one
  place, with no change to the shared client other code uses.
- Telling an error apart from a missing key is what lets the cache stop after the first failure.

## Consequences

- A slow Redis adds at most `PERMISSION_CACHE_REDIS_TIMEOUT` seconds to the first check of a request, plus at
  most the same again for the store after a miss.
- New code on the permission-check path that talks to Redis must use the raising `CacheService` methods inside
  the same timeout, and catch only `RedisError` and `TimeoutError`.
- An operator with a distant Redis can raise the timeout through the setting.

## Ticket

plane:SPARKTH-23

## Date

2026-12-14
