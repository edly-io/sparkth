# Analytics events

An analytics event is a row recording that something happened, written to a separate analytics
database and read back as a rate, a trend or a funnel. This guide covers the judgement around
one: whether it belongs in analytics at all, what its payload may carry, when it happened, and
which seam can safely record it.

Declaring an `AnalyticsEventSchema`, namespacing `event_type` under the plugin and calling
`register_event_schema` are in the [plugin development guide](backend-plugins.md).

An event type is a permanent public contract. Once rows exist, dashboards and saved queries
depend on the name, the fields and their meaning, so adding, renaming, splitting, merging or
dropping one is a decision to make deliberately and not a detail of the change that motivated
it.

## Analytics or audit? They fail differently on purpose

Sparkth has two event systems with deliberately opposite failure semantics. Pick before you
design anything.

| | Audit (`sparkth/lib/audit/`) | Analytics (`sparkth/lib/analytics/`) |
|---|---|---|
| Write fails | **Fail-closed** — the action does not proceed | Fail-open — the request succeeds, the error is logged |
| Ordering | Record committed *before* the handler runs | Written after the response |
| For | Security-relevant and AI actions: evidence | Rates, trends, funnels: measurement |
| Basis | NIST AU-5, ADR-0002 | Must not affect the request being measured |

**The rule:** if losing one record is unacceptable — compliance, security, "who did this" — it
is an audit event and already fail-closed. If the value is in the rate rather than any single
row, it is analytics.

Making an analytics event fail-closed does not stop data loss. When the analytics database is
unreachable the row cannot be written either way, so failing the request loses the event *and*
breaks the product. Only audit's ordering — record first, then act — gives integrity, and it
costs a hard dependency on a write. Analytics runs against a **separate** database
(`ANALYTICS_DATABASE_URL`), so that dependency would put course authoring behind a metrics
pipeline's maintenance window.

Analytics counts are lower bounds by design: events queued on `background_tasks` are discarded
whenever a route raises (see the "Known gap" note in `sparkth/plugins/compose/analytics/utils.py`). An
event that cannot tolerate that is audit-grade — route it to audit rather than hardening
analytics. The exception is an event a rate divides by: `compose.message_sent` goes out on a
detached task, like `compose.turn_failed`, so a turn that fails after storing its message still
counts on both sides of the failure rate. `compose.tool_invoked` is flushed on its own too, so the
tools of a failed turn are counted.

## Recording an event

1. Create the event with its `actor_id`, the id of the acting user.
2. `add()` it to an `AnalyticsEventBuffer`, which keeps it in memory.
3. `flush()` the buffer, which writes all of its events with one insert.

```python
from sparkth.lib.analytics import AnalyticsEventBuffer

event_buffer = AnalyticsEventBuffer()
event_buffer.add(FooCreated(actor_id=str(user.id), foo_id=foo.id))
background_tasks.add_task(event_buffer.flush)
```

- `FooCreated` stands for your own registered event class.
- Creating an event validates it. A wrong field raises there.
- A buffer belongs to one request or one task. Never share it between requests.

## Before adding one

- **What question cannot be answered today?** If an existing event already answers it, add
  nothing. Check carefully: `compose.turn_served.rag_used` looks like it covers "was
  retrieval skipped", but `false` cannot distinguish *declined* from *nothing to search*.
- **Where is the denominator?** A count without one answers nothing. "Refusal rate" needs the
  turns that were *not* refused, which usually means recording every decision rather than only
  the negative one.
- **Is it derivable from an event already recorded?** If so, two events for one fact means an
  invariant somebody has to monitor. Prefer one.
- **What does it cost?** Roughly one row per occurrence. Know the volume before committing to
  it.

## Payloads carry identifiers, lengths, flags and system-authored names only

Hard rule, no judgement call.

**"Names" means names the system chose** — a tool name, a provider, a model, an enum member.
Never a name a person typed: a document filename, a conversation title, a course name. If a
human or a model wrote the string, it does not go in a payload, however much it looks like
metadata.

So **never** put in a payload: message or course content, conversation or document titles and
filenames, prompts, model-authored reason strings, tool arguments or outputs, or exception
messages.

Record the shape of the thing, not the thing: a length instead of the text, a count instead of
the ids, a bounded enum instead of a free-text cause. A model-authored `refusal_reason` is the
classic trap — it reads like metadata and quotes the user's message. Leave it in the logs.

`extra="forbid"` on the base schema rejects unexpected *keys*. It cannot tell that a permitted
field holds course content.

## Timing

- `occurred_at` is the moment the event is created. It can not be passed.
- Create the event where the thing happens. An event created later carries the later time.
- `received_at` is set by the database when the row is written.

## Never catch

- `flush()` logs a failed write and drops its events, so a failed write never fails the request.
- No `try`/`except` around creating or adding one event.
- No bare `except Exception` anywhere in the write path.

## What a failure loses

| What fails | What is lost |
|---|---|
| Creating an event, in a route | The request fails and its flush never runs, so none of its events are written |
| Creating an event, outside a route | That event and the ones after it. The ones before it are flushed |
| Creating a tool event, while the agent runs | The reply fails and that event is lost. The ones before it are flushed |
| The write | Every event of that buffer. The error is logged with its traceback |

- One bad row loses the whole batch, because the batch is one insert.
- An event that is added and never flushed is not written.
- Counts in Explore are lower bounds.

## Choosing the seam

| Where the thing happens | How to record |
|---|---|
| A route that **returns** | One buffer per request. `background_tasks.add_task(event_buffer.flush)`, queued after all functional background work |
| A route that **raises** (`HTTPException`) | Background tasks are **discarded**, because FastAPI only attaches them to a response that is returned. Hand `event_buffer.flush()` to a detached task |
| Inside a detached task (e.g. the stream processor) | `await event_buffer.flush()`, outside any `try`/`except` guard |
| A service or classifier with no `BackgroundTasks` | Add to a buffer that the caller passes in and flushes. Never `await` a flush inline in a request path |
| A `try`/`except` handling the request's **own** failure | Detached task, never `await`. See *Recording a failure* below |

An event added *before* a later raise, which a rate depends on, takes the detached task too.

Two traps have both shipped as bugs here.

- **Queue analytics last.** Starlette runs the background queue as a plain sequential loop with
  no per-task isolation. A flush queued *ahead* of real work makes that work wait for the
  analytics database.
- **Never `await` a flush inside a `try`/`except` that handles the request's own failures.**
  Whatever escapes it is caught by that handler and becomes the user's error. In the streaming path
  this wrote a fake error into the instructor's transcript.

## Recording a failure

An event *about* a failure has to be recorded from inside the handler that handles it, which is
the one place the rule above forbids awaiting. **Hand the flush to a detached task instead of
awaiting it.**

```python
event_buffer = AnalyticsEventBuffer()
event_buffer.add(FooFailed(actor_id=str(user.id)))
task = asyncio.create_task(event_buffer.flush())
```

- Hold a reference to the task in a module-level set until it finishes, because asyncio only
  weakly references a task nothing awaits.
- The task runs outside the guard, so it can not delay or replace the error the user is already
  getting.
- `record_turn_failed` in `sparkth/plugins/compose/analytics/utils.py` is the shape to copy.

The same mechanism covers the two failure seams that look different but are not.

- **A route that raises.** FastAPI attaches `background_tasks` only to a response it *returns*,
  so a queued flush is discarded on exactly the paths a failure event exists for.
- **A handler inside an already-detached task.** This is the streaming path, where awaiting would
  put the write inside the `except BaseException` that turns any error into a persisted error
  message.

Both take the detached task. Prefer one funnel where the failures already converge. Every
streaming failure passes through `_persist_and_emit_error`, so that is one call site rather than
four. **The test must prove the row lands anyway**, because a test written against the happy
path passes while the event never fires.

## The seam may not know what happened yet

Expect this to be most of the work, and budget for it before promising a small change.

An event records that something *happened*, but the code at the seam frequently cannot say
whether it did:

- an upsert-safe write returns the row whether or not it created it (`attach_document`)
- a delete returns nothing, and destroys the evidence of what it removed (`detach_document`)
- a filter discards what it filtered before any caller sees it
  (`list_conversation_attachments`)
- a skip is computed, logged, and thrown away (`attach_owned_documents`)

Instrumenting these means changing the seam to report its own outcome — a return-type change,
not a call added. That is the right change and it is worth making: a method that quietly does
one of two different things is hard to reason about regardless of analytics.

But price it honestly. A return-type change reaches every caller **and every test double**. When
`list_conversation_attachments` widened from a list to a ready/unusable split, it reached sixteen
mocks across five test files that had nothing to do with attachments — more work than the events
themselves. Search for stubs of the method before you start, and change them by their patch
target: a blunt find-and-replace on `return_value=[]` silently rewrote a neighbouring mock of a
different method when that change was made.

## Recording more than one event

Add every event to the same buffer, then flush it once. In a route, queue that one flush.

Outside a route, add in a `try` and flush in the `finally`, so the events added before one
that fails to be created are still written. A single event does not need it.

```python
event_buffer = AnalyticsEventBuffer()
try:
    for foo in foos:
        event_buffer.add(FooCreated(actor_id=actor_id, foo_id=foo.id))
finally:
    await event_buffer.flush()
```

## Tests

Drive the real endpoint and assert on rows that actually landed in `raw_events` — see
`sparkth/plugins/compose/tests/test_analytics_producers.py`. Asserting that a mocked buffer was
called proves the call site exists, not that a row is produced.

Prove the test has bite: delete the `add()` call and confirm the test fails. On a seam that raises, that
check is mandatory — a test written against the happy path passes while the feature is entirely
broken.

A read test that needs a past date takes the event's `to_dict()`, changes `occurred_at` and inserts
the row into `raw_events` on its own session.

A test that asserts on rows written from a detached task must join that task first, not yield to
the event loop and hope. The compose tests use `join_live_tasks` for this; a fixed number of
`asyncio.sleep(0)` calls is not a substitute, because the writes go through database worker
threads rather than loop turns.

## Migrations

New event types are rows in the existing `raw_events` table. **No migration.**

## Versioning

An event schema is open to extension and closed to editing: once rows are recorded under a version, its class never
changes. Any change to the fields is a new version, with no migration. Add a subclass of the existing class with the
next `version` and a `V<n>` suffix (for example `FooV2` extends `Foo`), and give each added field a default, so a
payload recorded under an earlier version is valid under the new one too. Keep every version registered: Explore
reads each field from the versions whose schema declares it, so dropping an old class would hide the rows recorded
under it.
