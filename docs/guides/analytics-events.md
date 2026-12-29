# Analytics events

An analytics event records that something happened in Sparkth, such as a login or a message sent to Compose. The
**Analytics** pages count these events to show how Sparkth is used. This page explains when to add an event, what it
may hold and how to record it.

## Terminology

| Term              | Meaning                                                                                                                                                                    |
|-------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| **Event**         | One row that says something happened, such as one login.                                                                                                                   |
| **Event type**    | The name of a kind of event. A plugin's starts with the plugin's name, such as `compose.message_sent`. One of core starts with what it is about, such as `user.logged_in`. |
| **Event schema**  | The class that lists the fields of an event type. It extends `AnalyticsEventSchema`.                                                                                       |
| **Payload**       | The values of those fields for one event, such as `{"message_length": 42}`.                                                                                                |
| **Version**       | The number of an event schema. A change to the fields needs a new version.                                                                                                 |
| **Actor**         | The user who caused the event, stored as their id.                                                                                                                         |
| **Detached task** | An `asyncio` task that nothing waits for. It runs even when the request fails.                                                                                             |
| **Explore**       | The page under **Analytics** that can chart any event type.                                                                                                                |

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

|                              | Analytics event                                      | Audit event                       |
|------------------------------|------------------------------------------------------|-----------------------------------|
| **Answers**                  | How often does this happen?                          | Who did this, and when?           |
| **If it cannot be recorded** | The request still succeeds, and the error is logged. | The action does not happen.       |
| **Can a row be missing?**    | Yes. The counts mean "at least".                     | No.                               |
| **Example**                  | How many messages are sent to Compose each day.      | Who gave a user the `admin` role. |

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

**Warning:** the schema rejects a field it does not know, but it cannot tell that a field holds private text. Check
every `str` field yourself.

## Add an event

**1. Describe and register the event.** [Analytics events](backend-plugins.md#analytics-events) in the backend guide
shows how. This page uses its `FooCreated` event.

An event of core is registered in `sparkth/core/analytics/__init__.py` instead, with `ANALYTICS_EVENTS.add_item`.

**2. Record it.** In a route, add it as the last background task:

```python
background_tasks.add_task(
    emit_event,
    FooCreated.event_type,
    FooCreated.version,
    {"title_length": len(foo.title)},
    actor_id=str(user.id),
    occurred_at=foo.created_at,
)
```

**3. Check it.** Do the action in the web app, then open **Analytics** and **Explore**, and pick the event. You need
the `analytics.read` and `user.read` permissions, which the `admin` role has.

### Set the time

`occurred_at` is when the thing happened, not when the event is saved. Without it, Sparkth uses the time of saving,
which can be minutes later for a streamed answer.

| What happened                                    | Use                                                          |
|--------------------------------------------------|--------------------------------------------------------------|
| Something that is stored, such as a message      | The time on its row, such as `message.created_at`.           |
| Something that leaves no row, such as a deletion | `datetime.now(timezone.utc)`, read at the moment it happens. |

### Choose how to record it

| Where it happens                                     | How to record it                                                                                                                                                       |
|------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| A route that returns a response                      | `background_tasks.add_task(emit_event, ...)`, after every other background task.                                                                                       |
| A route that raises, or can raise later              | A detached task. FastAPI drops the background tasks of a route that raises.                                                                                            |
| An `except` block that handles the request's failure | A detached task. See [Recording a failure](#recording-a-failure).                                                                                                      |
| A service or a helper that a route calls             | Let the route pass in a way to record it, as `ComposeTurnAnalytics` in `sparkth/plugins/compose/analytics/utils.py` does. Do not `await` it, or the user waits for it. |
| Work that already runs in the background             | `await emit_event(...)`, outside every `try` block.                                                                                                                    |

Three mistakes to avoid:

- **Do not record something that did not happen.** For example, attaching a document that is already attached changes
  nothing. If the function does not say whether it changed anything, make it return that first.
- **Do not add other background tasks after the event.** They run in order, so when recording the event fails, the
  tasks after it do not run.
- **Do not catch the error of `emit_event`.** The user already has their response, and the error in the server log is
  how you find out that events are missing.

### Recording a failure

An event about a failure is recorded in the code that handles the failure. Do not `await` it there. If recording it
also failed, the user would see that error in place of the real one. Start a detached task, then raise as usual:

```python
except FooUnavailableError as exc:
    record_foo_failed(foo_id=foo.id, actor_id=str(user.id))
    raise HTTPException(status_code=503, detail=_("Foo is not available")) from exc
```

Here `record_foo_failed` is a function you write, which starts the task. Keep a reference to the task until it
finishes, or Python can drop it early. `record_turn_failed` in `sparkth/plugins/compose/analytics/utils.py` and
`detach` in `sparkth/plugins/compose/detached.py` show how.

### Record several events together

Use `emit_events` for events that belong together, such as a Compose answer and the tools it used. It takes a list of
`PendingEvent`, and saves all of them or none:

```python
await emit_events(
    [
        PendingEvent(
            FooCreated.event_type,
            FooCreated.version,
            {"title_length": len(foo.title)},
            actor_id=str(user.id),
            occurred_at=foo.created_at,
        )
        for foo in foos
    ]
)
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

Call the real route, then check the row that was saved. A test that only checks that `emit_event` was called does not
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
- Remove the call that records the event and check that the test fails, above all for a route that raises.
- When a detached task records the event, wait for the task before you check the row. Compose's tests use
  `join_live_tasks` for this.

`sparkth/plugins/compose/tests/test_analytics_producers.py` has more examples.

## Troubleshooting

| Problem                            | What to check                                                               |
|------------------------------------|-----------------------------------------------------------------------------|
| The plugin does not load           | The event type starts with the plugin's name and a dot.                     |
| `UnknownEventTypeError` in the log | The event is registered, with the version that you record.                  |
| `ValidationError` in the log       | The payload has every field of the schema, and no other field.              |
| No row, and no error in the log    | The route raises, so its background tasks are dropped. Use a detached task. |
| Events are in the wrong order      | `occurred_at` is set to the time that the thing happened.                   |

## Read next

- [Backend plugin development](backend-plugins.md#analytics-events): describe and register an event, and show
  its numbers.
- [Audit events](audit-events.md): record who did what.
- [Analytics](../user-guide/analytics.md): what the **Analytics** pages show.
- [Public library reference](../reference/lib.md#analytics): the classes and functions in detail.
