# A session that writes grants never reads or writes the Redis grant cache

## Context

Permission checks read a user's grants through a per-request memo (on the session) and a shared Redis entry
validated by a global generation token. Grant-writing functions mark their session, and the generation is
replaced only after that session commits, from a task scheduled by a SQLAlchemy `after_commit` listener.
Two gaps follow from that:

- A check on a session that holds uncommitted grant writes reads those writes (autoflush). Storing the result in
  Redis under the current generation would publish grants that may still roll back. A rollback never replaces
  the generation, so the bad entry would authorize for up to `PERMISSION_CACHE_TTL` seconds.
- Right after a marked session commits, the replacement task may not have run yet. A check later in the same
  session could read the old entry from Redis and miss its own committed change.

## Decision

- While a session is marked as having written grants, its checks use only the memo and the database. They never
  read or write a Redis grant entry.
- After a marked session commits, the session keeps a flag to bypass Redis for the rest of its life. It still
  uses the memo.
- When `PERMISSION_CACHE_TTL` is `0`, a marked commit schedules no generation replacement and makes no Redis call.
- The mark is set inside each grant-writing function before its first write, and before any commit the function
  makes itself. It is cleared when the root transaction ends, never by a savepoint rollback.

## Why

- Only committed grants can reach the shared cache, so a rollback cannot leak access.
- A request always sees its own committed changes, whatever the timing of the replacement task.
- The test suite runs with the cache off and creates roles through committing functions. Without the TTL guard,
  every such test would try to reach a real Redis.
- A savepoint rollback (an `IntegrityError` caught inside a write) must not drop the mark for writes made
  earlier in the same transaction. An extra replacement is harmless; a missed one is not.

## Consequences

- Requests that write grants pay a database read for each further user they check. Grant writes are rare.
- Other requests can still read an old entry in the short window between a commit and its replacement task
  reaching Redis. The window is bounded by one Redis round trip, and by `PERMISSION_CACHE_TTL` if Redis fails.
- New code that writes grant tables marks the session before writing, not after.

## Ticket

plane:SPARKTH-23

## Date

2026-12-14
