# Analytics events

An analytics event records that something happened in Sparkth, such as a login or a message sent to Compose. This page
explains when to add an event, what it may hold and how to record it.

## Terminology

| Term              | Meaning                                                                                                                                                                        |
|-------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| **Event**         | One row that says something happened, such as one login.                                                                                                                       |
| **Event type**    | The name of a kind of event. A plugin's starts with the plugin's name, such as `compose.message_sent`. One of core starts with the core module name, such as `user.logged_in`. |
| **Event schema**  | The class that lists the fields of an event type. It extends `AnalyticsEventSchema`.                                                                                           |
| **Payload**       | The values of those fields for one event, such as `{"message_length": 42}`.                                                                                                    |
| **Buffer**        | An `AnalyticsEventBuffer`. It holds events in memory until they are written to the database together.                                                                          |
| **Flush**         | To write the events of a buffer to the database, with `flush()`.                                                                                                               |
| **Version**       | The number of an event schema. A change to the fields needs a new version.                                                                                                     |
| **Actor**         | The user who caused the event, stored as their id.                                                                                                                             |
| **Detached task** | An `asyncio` task that nothing waits for. It runs even when the request fails.                                                                                                 |
| **Explore**       | The page under **Analytics** that can chart any event type.                                                                                                                    |

## Where the code lives

| Path                                     | What it holds                                                                                |
|------------------------------------------|----------------------------------------------------------------------------------------------|
| `sparkth/lib/analytics/`                 | The public library for analytics. The only analytics code a plugin imports, except in tests. |
| `sparkth/core/analytics/schemas/`        | The events of core, such as `user.logged_in`.                                                |
| `sparkth/plugins/compose/analytics/`     | The events of Compose, and the functions that record them. The fullest example.              |
| `sparkth/plugins/googledrive/analytics/` | The event of the Google Drive plugin. A small example.                                       |
| `sparkth/migrations/analytics/`          | The migrations of the analytics database.                                                    |
| `frontend/app/dashboard/analytics/`      | The **Analytics** pages.                                                                     |

Events are stored in a database of their own, which `ANALYTICS_DATABASE_URL` points to.

## Where to add code

| To add                     | Put it in                                                                                    |
|----------------------------|----------------------------------------------------------------------------------------------|
| An event of a plugin       | `sparkth/plugins/<plugin>/analytics.py`, with its tests in `sparkth/plugins/<plugin>/tests/` |
| An event of core           | `sparkth/core/analytics/schemas/v1/`, with its tests in `tests/analytics/`                   |
| A chart or a total         | See [Show the numbers](backend-plugins.md#show-the-numbers)                                  |
| A test that needs Postgres | `tests/analytics/pg/`. Run it with `make test.backend.analytics`                             |

A new event type needs no migration.

## Analytics or audit?

Sparkth also has [audit events](audit-events.md). Choose between the two before you write any code:

|                              | Analytics event                                                        | Audit event                       |
|------------------------------|------------------------------------------------------------------------|-----------------------------------|
| **Answers**                  | How often does this happen?                                            | Who did this, and when?           |
| **If it cannot be recorded** | The request still succeeds, the error is logged and the event is lost. | The action does not happen.       |
| **Can a row be missing?**    | Yes. The counts mean "at least".                                       | No.                               |
| **Example**                  | How many messages are sent to Compose each day.                        | Who gave a user the `admin` role. |

If losing one row is not acceptable, use an audit event. A login is both, so it has one event in each.

## Before adding one

Saved views and charts depend on an event's name and fields, so both are hard to change later. Answer these first:

| Question                                 | Why it matters                                                                           |
|------------------------------------------|------------------------------------------------------------------------------------------|
| What can we not answer today?            | If an existing event already answers it, do not add one.                                 |
| What is the count compared with?         | A share needs both sides. To know how often a search finds nothing, record every search. |
| Can it be worked out from another event? | Two events for one fact can disagree. Keep one.                                          |
| How many rows will it add?               | Each occurrence adds a row, so an event on every message adds up fast.                   |

## What a payload may hold

A payload describes what happened. It never holds anything that a person or an AI model wrote.

| Never record                          | Record this instead                                       |
|---------------------------------------|-----------------------------------------------------------|
| The text of a message or a course     | Its length                                                |
| The name of a document                | Its id                                                    |
| The title of a conversation           | Its id                                                    |
| The arguments or the output of a tool | The name of the tool                                      |
| The message of an exception           | A cause from a fixed list, such as `"provider_api_error"` |
| The reason that an AI model gives     | A flag, such as `refused: true`                           |

Names that Sparkth itself chooses are fine, such as the name of a tool, a provider or a model.

!!! warning "The schema does not catch private text"
    It rejects a field that it does not know, but it cannot tell what a field holds. Check every `str` field yourself.

## Add an event

**1. Describe and register the event.** [Analytics events](backend-plugins.md#analytics-events) in the backend guide
shows how. This page uses its `FooCreated` event.

An event of core is registered in `sparkth/core/analytics/__init__.py` instead, with `ANALYTICS_EVENTS.add_item`.

**2. Record it.** Create the event and add it to a buffer:

```python
event_buffer = AnalyticsEventBuffer()
event_buffer.add(FooCreated(actor_id=str(user.id), title_length=len(foo.title)))
```

`AnalyticsEventBuffer` is in `sparkth.lib.analytics`. Each request or task needs a buffer of its own.

**3. Flush the buffer.** Nothing is saved until you do. There are two common ways:

| How                                             | When to use it                                                                              | Why                                                                             |
|-------------------------------------------------|---------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------|
| `background_tasks.add_task(event_buffer.flush)` | In a route that returns a response.                                                         | The user gets the response first, and does not wait for the analytics database. |
| `await event_buffer.flush()`                    | In code that no user waits for, such as a background job, a detached task or a CLI command. | It is simpler, and the events are written before the next line runs.            |

`await event_buffer.flush()` works in a route too, but the response then waits for the analytics database. Do not leave
out the `await`, or nothing is written. [Choose how to flush the buffer](#choose-how-to-flush-the-buffer) covers the
other cases, such as a route that raises.

**4. Check it.** Do the action in the web app, then open **Analytics** and **Explore**, and pick the event. You need
the `analytics.read` and `user.read` permissions, which the `admin` role has.

### Create the event where it happens

An event takes its time from the moment you create it, and you cannot pass another time. Create it right after the
thing happens, even when you flush the buffer later. For example, create the event for a sent message when the message
is saved, not when the answer is ready.

### Choose how to flush the buffer

| Where it happens                                     | How to flush the buffer                                                                                                                                                 |
|------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| A route that returns a response                      | `background_tasks.add_task(event_buffer.flush)`, after every other background task.                                                                                     |
| A route that raises, or can raise later              | In a detached task. FastAPI drops the background tasks of a route that raises. Compose does this for its messages and tool calls, so a failed answer still counts them. |
| An `except` block that handles the request's failure | In a detached task. See [Recording a failure](#recording-a-failure).                                                                                                    |
| A service or a helper that a route calls             | Do not flush there. Take the buffer as an argument and add to it. The route flushes it.                                                                                 |
| Work that already runs in the background             | `await event_buffer.flush()`, outside every `try` block that handles the work's own errors.                                                                             |

Three mistakes to avoid:

- **Do not record something that did not happen.** For example, attaching a document that is already attached changes
  nothing. If the function does not say whether it changed anything, make it return that first.
- **Do not add other background tasks after the flush.** They run in order, so they would wait for the analytics
  database.
- **Do not catch the error of creating an event.** It means that a field is wrong, and catching it hides the mistake.

### What is lost when something fails

| What fails                                                | What is lost                                                                                         |
|-----------------------------------------------------------|------------------------------------------------------------------------------------------------------|
| Creating an event in a route                              | The request fails, and none of its events are written.                                               |
| Creating an event in background work                      | That event and the ones after it. The ones before it are written, if you flush in a `finally` block. |
| Creating an event for a tool call, while an AI agent runs | The answer fails, and that event is lost. The ones before it are written.                            |
| Writing the events to the database                        | Every event of that buffer. `flush()` logs the error and does not raise it.                          |
| Nothing, but the buffer is never flushed                  | Every event of that buffer, with no error in the log.                                                |

### Recording a failure

An event about a failure is recorded in the code that handles the failure. Do not `await` the flush there, or the user
waits for the analytics database before they see the error. Flush in a detached task, then raise as usual:

```python
except FooUnavailableError as exc:
    event_buffer = AnalyticsEventBuffer()
    event_buffer.add(FooFailed(actor_id=str(user.id)))
    detach(event_buffer.flush())
    raise HTTPException(status_code=503, detail=_("Foo is not available")) from exc
```

Here `detach` is a function of your plugin that starts the task and keeps a reference to it until it finishes, or
Python can drop the task early. Copy it from `sparkth/plugins/compose/detached.py`.

### Record several events together

Add every event to the same buffer and flush it once. The events are written together, so either all of them are saved
or none.

In background work, flush in a `finally` block. If one event cannot be created, the ones before it are still written:

```python
event_buffer = AnalyticsEventBuffer()
try:
    for foo in foos:
        event_buffer.add(FooCreated(actor_id=str(user.id), title_length=len(foo.title)))
finally:
    await event_buffer.flush()
```

## Versioning

Never rename an event type that is in use, or change its fields. To change the fields, add a new version that extends
the last one, and give every new field a default:

```python
class FooCreatedV2(FooCreated):
    version = 2

    has_image: bool = False
```

Record the new version from then on, and keep the old class registered. Without it, **Explore** cannot read the
fields of the old rows.

## Testing

Call the real route, then check the row that was saved. A test that only checks that the buffer was used does not
show that a row is saved.

```python
from sqlalchemy import select

from sparkth.core.analytics.models import raw_events


async def test_creating_a_foo_records_an_event(client, current_user, default_user_roles, analytics_session) -> None:
    await client.post("/api/v1/foo/", json={"title": "Bar"})

    rows = await analytics_session.execute(select(raw_events).where(raw_events.c.event_type == "foo.created"))

    assert [row["payload"] for row in rows.mappings()] == [{"title_length": 3}]
```

- `raw_events` is the table of events. Tests import it from core, because the public library does not have it.
- `analytics_session`, from `sparkth/lib/testing.py`, opens the analytics test database.
- Remove the call to `add()` and check that the test fails, above all for a route that raises.
- When a detached task flushes the buffer, wait for the task before you check the row. Compose's tests use
  `join_live_tasks` for this.

To test a chart that needs events from the past, change the time in the event's `to_dict()` and insert the
row yourself:

```python
row = {**FooCreated(actor_id="1", title_length=3).to_dict(), "occurred_at": datetime(2026, 1, 1, tzinfo=timezone.utc)}
await analytics_session.execute(raw_events.insert().values(row))
await analytics_session.commit()
```

`sparkth/plugins/compose/tests/test_analytics_producers.py` has more examples.

## Troubleshooting

| Problem                                                  | What to check                                                                                  |
|----------------------------------------------------------|------------------------------------------------------------------------------------------------|
| The plugin does not load                                 | The event type starts with the plugin's name and a dot.                                        |
| The request fails with a `ValidationError`               | The event has an `actor_id` and every field of the schema, and no other field.                 |
| The request fails with a `TypeError` about `occurred_at` | You pass a time to the event. Remove it.                                                       |
| The event is not listed in **Explore**                   | The event is registered. An event that is not registered is still saved.                       |
| `Failed to write ... analytics events` in the log        | The analytics database runs, and its migrations are applied with `make migrations`.            |
| No row, and no error in the log                          | The buffer is flushed. A route that raises drops its background tasks, so use a detached task. |

## Read next

- [Backend plugin development](backend-plugins.md#analytics-events): describe and register an event, and show
  its numbers.
- [Audit events](audit-events.md): record who did what.
- [Analytics](../user-guide/analytics.md): what the **Analytics** pages show.
- [Public library reference](../reference/lib.md#analytics): the classes and functions in detail.
