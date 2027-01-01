# Backend plugin development

A backend plugin adds API routes, AI tools, settings or other features to the Sparkth server. This page explains the
terms and shows how to build one, step by step, with a made-up plugin called `foo`.

The [frontend plugin development guide](frontend-plugins.md) covers the other half of a plugin, the part that runs in
the browser.

## Terminology

| Term               | Meaning                                                                                                      |
|--------------------|--------------------------------------------------------------------------------------------------------------|
| **Plugin**         | A pluggable feature that can be turned on and off. It has a backend part, and often a frontend part.         |
| **Core**           | The part of Sparkth that belongs to no plugin, in `sparkth/core/`.                                           |
| **Public library** | The code that plugins may import: `sparkth/lib/` for core, and `sparkth/plugins/<plugin>/lib/` for a plugin. |
| **Hook**           | A place where core or a plugin lets other plugins add something, such as a tool for the AI to call.          |

## Plugin Directory

Each plugin has one folder in `sparkth/plugins/`. Most plugins use these files:

```text
sparkth/plugins/foo/
  __init__.py
  plugin.py         # the plugin class
  constants.py      # the plugin's constants
  config.py         # each user's settings for the plugin, and any environment variables it reads
  routes.py         # the plugin's API routes
  permissions.py    # the plugin's permissions
  tools.py          # the plugin's tools
  agent.py          # the plugin's agent to be added to Compose's team of agents
  models.py         # the plugin's database tables
  exceptions.py     # the plugin's exceptions
  assets/           # the plugin's assets such as prompts etc
  locale/           # the plugin's translations
  lib/              # what other plugins may import
  tests/            # the plugin's tests
```

Two rules apply to every file:

- The public API for sparkth's core is `sparkth.lib`. Never import directly from a core module such as `sparkth.core`, 
  `sparkth.llm`, `sparkth.rag` etc.
- The public API for a plugin is its `lib/`, such as `sparkth.plugins.compose.lib`. Never import any other
  file of another plugin. A plugin can import its own files directly.

## Create a plugin

**1. Name it.** Write the name once, as a constant:

```python
# sparkth/plugins/foo/constants.py
FOO_PLUGIN_NAME = "foo"
```

**2. Add the plugin class:**

```python
# sparkth/plugins/foo/plugin.py
from sparkth.lib.plugins import SparkthPlugin
from sparkth.plugins.foo.constants import FOO_PLUGIN_NAME


class FooPlugin(SparkthPlugin):
    def __init__(self) -> None:
        super().__init__(FOO_PLUGIN_NAME)
```

**3. Add the class to the `PLUGINS` list** in `sparkth/core/config.py`, as `"<module>:<class>"`:

```python
PLUGINS = [
    ...,
    "sparkth.plugins.foo.plugin:FooPlugin",
]
```

Restart the server to load it.

**NOTE:** If a plugin fails to load, Sparkth writes the error to the log and starts without it.

### Plugin Names

A name uses lowercase letters, digits and single hyphens, and no two plugins can have the same one. Choose it with
care: it is part of the plugin's web addresses and of its data, so it cannot change after a release.

| Where the name is used            | Example                                  |
|-----------------------------------|------------------------------------------|
| The address of its API routes     | `/api/v1/foo`                            |
| The address of its page           | `/dashboard/foo`                         |
| The names of its analytics events | `foo.created`                            |
| Its record in the database        | The switch and the settings of each user |

### Where to register things

Sparkth can create the plugin class more than once, for example in tests. That decides where each thing goes:

| Register in                          | What                                                                                          |
|--------------------------------------|-----------------------------------------------------------------------------------------------|
| `__init__` of the plugin class       | Routes, tools, settings, frontend metadata, analytics events, agents and content contributors |
| The top level of a module            | Permissions, scopes and exception responses, because registering one twice is an error        |
| `__init__.py` of the plugin's folder | The translations folder                                                                       |

## Settings

A plugin can have settings. Each user fills in their own on the **Settings** page.
Skip this section if the plugin has none.

**1. Describe the settings** in a class. Sparkth checks what a user enters against it, and builds the form from it:

```python
# sparkth/plugins/foo/config.py
from pydantic import Field

from sparkth.lib.plugins import PluginConfig, secret


class FooConfig(PluginConfig):
    api_url: str = Field(..., description="Address of the Foo server")
    api_key: str = Field(..., description="Foo API key", json_schema_extra=secret(masked=True))
```

**2. Register the class** in `__init__` of the plugin class:

```python
CONFIG_SCHEMAS.add_item(self, FooConfig)
```

Import `CONFIG_SCHEMAS` from `sparkth.lib.config.hooks`. The form shows only when the plugin's frontend part adds a
[settings row](frontend-plugins.md#settings).

### Secret fields

Mark every password and key as secret. The API then never returns the full value, and the form shows it as dots:

| For                         | Use                             | What the user sees later                |
|-----------------------------|---------------------------------|-----------------------------------------|
| A password                  | `secret()`                      | Only that it is set                     |
| An API key or token         | `secret(masked=True)`           | The last characters, such as `****2345` |
| A secret with several lines | `secret(ConfigWidget.TEXTAREA)` | Only that it is set                     |

### Read the settings

Use `load_plugin_config` in a tool. It returns the settings of the user who is making the request:

```python
config = await load_plugin_config(FOO_PLUGIN_NAME, FooConfig)
```

| It raises                  | When                                        |
|----------------------------|---------------------------------------------|
| `PluginNotConfiguredError` | The user has not saved any settings.        |
| `PluginConfigInvalidError` | The saved settings no longer fit the class. |
| `NoAuthenticatedUser`      | Nobody is signed in, as on `/ai/mcp`.       |

Do not catch the first two. Their message tells the user to go to the **Settings** page.

!!! warning "Never take settings or passwords as arguments of a tool"
    An AI model writes the arguments of a tool, so it could send anything. It would also have to ask the user for the
    password in the chat.

A plugin for an LMS also has a tool that checks the settings, such as `canvas_check_settings` in
`sparkth/plugins/canvas/tools.py`. Its description tells the model never to ask the user for a password.

### Let users pick an AI model

A plugin that uses AI needs to know which AI key and model to use. Add these two fields:

```python
# sparkth/plugins/foo/config.py
from pydantic import Field

from sparkth.lib.plugins import ConfigWidget, PluginConfig, widget


class FooConfig(PluginConfig):
    llm_config_id: int | None = Field(
        default=None,
        description="The AI key to use",
        json_schema_extra=widget(ConfigWidget.LLM_CONFIG),
    )
    llm_model_override: str | None = Field(
        default=None,
        description="Use this model in place of the one saved with the key",
        json_schema_extra=widget(ConfigWidget.LLM_MODEL),
    )
```

Then register an adapter, a class that runs when settings are saved and read:

```python
CONFIG_ADAPTERS.add_item(self, LLMConfigAdapter())
```

Import `CONFIG_ADAPTERS` from `sparkth.lib.config.hooks` and `LLMConfigAdapter` from `sparkth.lib.llm`. The adapter
checks that the key belongs to the user and that the model fits the key. Without it, nothing checks that.

To add a check of your own, extend the adapter and register your class in its place. This one checks an `api_url`
setting:

```python
# sparkth/plugins/foo/adapter.py
from typing import Any

from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.llm import LLMConfigAdapter


class FooConfigAdapter(LLMConfigAdapter):
    async def preprocess_config(
        self, *, session: AsyncSession, user_id: int, incoming_config: dict[str, Any]
    ) -> dict[str, Any]:
        config = await super().preprocess_config(session=session, user_id=user_id, incoming_config=incoming_config)
        if not str(config.get("api_url")).startswith("https://"):
            raise ValueError("api_url must start with https://")
        return config
```

| Method               | When it runs                                                                                             |
|----------------------|----------------------------------------------------------------------------------------------------------|
| `preprocess_config`  | Before the settings are checked and saved, so a value can be missing. Raise `ValueError` to refuse them. |
| `postprocess_config` | Before the settings are returned. Use it to add values for the frontend.                                 |
| `sync_cache`         | After the settings change. Use it to clear what the plugin has cached.                                   |

Call `super()` first in the first two, so that the checks of the key still run.

## API routes

Write the routes with a FastAPI router. Every route needs a permission check, and `plugin.use` is the permission to use
one plugin:

```python
# sparkth/plugins/foo/routes.py
from fastapi import APIRouter, Depends

from sparkth.lib.permissions import PLUGIN_USE
from sparkth.lib.permissions.scopes import PLUGIN
from sparkth.plugins.foo.constants import FOO_PLUGIN_NAME

router = APIRouter(dependencies=[Depends(PLUGIN_USE.require_for_object(PLUGIN, object_id=FOO_PLUGIN_NAME))])


@router.get("/hello")
async def say_hello() -> dict[str, str]:
    return {"message": "Hello from foo"}
```

Register the router in `__init__` of the plugin class, with `register_router` from `sparkth.lib.routes`:

```python
register_router(self, router)
```

The route is then at `/api/v1/foo/hello`. A plugin registers one router. To split the routes over several files,
include the other routers in that one.

A plugin can also declare its own permissions, such as one to delete a foo. The
[permissions guide](permissions.md#declare-a-permission) shows how.

### Who can reach plugin routes?

Sparkth checks two things before a route of a plugin runs. If either one fails, the answer is a 403:

| Check                                    | Who controls it                                                       | Who adds it              |
|------------------------------------------|-----------------------------------------------------------------------|--------------------------|
| The plugin is turned on                  | Each user on the **Settings** page, and an administrator for everyone | Sparkth, for every route |
| The user has `plugin.use` for the plugin | An administrator, with [roles](permissions.md#roles)                  | You, on the router       |

An administrator turns a plugin off for everyone with `PATCH /api/v1/plugins/{plugin_name}/system`, which needs the
`plugin.manage` permission. The [REST API docs](https://sparkth.edly.space/docs) have the details.

A route that shows data of the whole platform, such as an analytics page, can stay open when the plugin is turned off.
Put `@platform_wide` from `sparkth.lib.routes` below its route decorator. Its permission check still applies.

### Routes without a signed-in user

Some routes are called by another service and not by a user, such as the Slack webhook. They cannot check `plugin.use`:

1. Leave the permission check off that route.
2. Check the caller in another way, such as a signature on the request.
3. Add the route to `UNGATED_PLUGIN_ROUTES` in `tests/core/test_plugin_route_gates.py`, with the reason. That test
   fails for every plugin route that has no check and is not on the list.

!!! warning "Turning a plugin off does not close these routes"
    Sparkth does not know who is calling, so it cannot check whether the plugin is on for them.

### Rendering plugin exceptions as HTTP responses

Raise a plain exception in the plugin, and choose its HTTP status in one place:

```python
# sparkth/plugins/foo/exceptions.py
class FooLockedError(Exception):
    """Somebody else is changing the foo."""
```

```python
# sparkth/plugins/foo/plugin.py, at the top level of the module
register_exception_handler(FooLockedError, 409)
```

Import `register_exception_handler` from `sparkth.lib.exceptions.handlers`. Any route that raises `FooLockedError` then
answers with status 409 and the message of the exception. Exceptions that extend it get the same status.

## Frontend Metadata

The backend plugin declares its title, description, icon and sidebar link, and the frontend shows them. Register them
in `__init__` of the plugin class:

```python
DISPLAY_INFO.add_item(self, DisplayInfo(gettext_noop("Foo"), gettext_noop("Keeps track of your foos"), icon="plus"))
SIDEBAR_ENTRIES.add_item(self, SidebarEntry(gettext_noop("Foo"), icon="plus", order=5))
FRONTEND_APPS.add_item(self, FrontendApp())
```

| Hook              | What it adds                                          | When to use it                                        |
|-------------------|-------------------------------------------------------|-------------------------------------------------------|
| `DISPLAY_INFO`    | The title, description and icon                       | Always. Without it, users see only the plugin's name. |
| `SIDEBAR_ENTRIES` | The link in the sidebar. A lower `order` comes first. | When the plugin has a page                            |
| `FRONTEND_APPS`   | The mark that the plugin has a page                   | When the plugin has a page                            |

Import all of them from `sparkth.lib.frontend.hooks`. `gettext_noop`, from `sparkth.lib.i18n`, marks the text for
[translation](#translations-optional). The frontend part of the plugin has to provide
[the icon and the page](frontend-plugins.md#3-define-the-plugin-indexts).

## Tools

A tool is an async function that an AI model can call. The model reads its name, its docstring and its arguments to
decide when to call it, so write them for the model:

```python
# sparkth/plugins/foo/tools.py
from sparkth.lib.mcp.hooks import Tool


async def foo_create(title: str) -> dict[str, str]:
    """Create a foo and return its title.

    Args:
        title: The title of the foo.
    """
    return {"title": title}


FOO_TOOLS = [Tool(foo_create, category="foo", approval_required=True)]
```

Register the tools in `__init__` of the plugin class, with `MCP_TOOLS` from `sparkth.lib.mcp.hooks`:

```python
MCP_TOOLS.add_items(self, FOO_TOOLS)
```

| Option of `Tool`       | What it does                                                                                                                                                                                                                                       |
|------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `category`             | Groups tools. Optional.                                                                                                                                                                                                                            |
| `approval_required`    | In Compose, the user has to confirm each call. Use it for a tool that creates a course or deletes something. The MCP server does not ask.                                                                                                          |
| `status`               | In Compose, what the user reads while the tool runs. Mark it with `gettext_noop`. It may name the call's whole-number arguments in braces, e.g. `{module_number}`. The attempt is added when the agent calls the tool again with the same numbers. |
| `status_after`         | In Compose, what the user reads once a call has run, while the agent works on its result. It may name the call's whole-number arguments in braces. The agent's own status returns when it is not set.                                              |
| `status_after_failure` | In Compose, what the user reads once a call has failed or its arguments were rejected. It may name the call's whole-number arguments in braces, and shows the attempt the next call will have. The agent's own status returns when it is not set.  |

### Who can use plugin MCP tools?

A tool can be called from two places, and they check different things:

| Called from               | The user is known | What Sparkth checks                                                    |
|---------------------------|-------------------|------------------------------------------------------------------------|
| Compose                   | Yes               | The plugin is on for the user, and the user has `plugin.use` for it.   |
| The MCP server, `/ai/mcp` | No                | Only that an administrator has not turned the plugin off for everyone. |

!!! warning "Anyone who can reach the MCP server can call its tools"
    If a tool must not run for everyone, check that inside the tool.

### Who is calling a tool

A tool that works for one user gets the id of that user from `current_user_id()`, in `sparkth.lib.auth`. Never take a
user id as an argument, because the model could send the id of somebody else. On `/ai/mcp` there is no user, so the
call raises `NoAuthenticatedUser`.

### Tell the model what went wrong

Raise `ToolFailure`, from `sparkth.lib.mcp.exceptions`, when the model can fix the problem. Say what is wrong and what
to change:

```python
raise ToolFailure("The title is empty. Send a title and try again.")
```

The model also sees the message of the two [settings errors](#read-the-settings). For any other exception, an agent
learns only that the tool failed, and the cause goes to the log. The model can repeat a message to the user, so never
put file paths or stored values in it.

### Tool executions are audited

Sparkth records every call of a tool in the audit log, so you add nothing for that. If the record cannot be saved, the
tool does not run. Passwords and tokens are removed by the name of the argument, so do not hide a secret in an argument
with another name.

## Audit events

The audit log records who changed what. Add an event when the plugin changes something important outside a tool, such
as connecting a Slack workspace. Put `foo` in front of its name, such as `foo.connected`. The [audit events
guide](audit-events.md#declaring-an-event) shows how, and `sparkth/plugins/slack/audit.py` is an example.

## Analytics events

An analytics event counts how often something happens. The [analytics events guide](analytics-events.md) explains what
to record and when.

**1. Describe the event.** Its name starts with the plugin's name and a dot, or the plugin does not load:

```python
# sparkth/plugins/foo/analytics.py
from sparkth.lib.analytics import AnalyticsEventSchema


class FooCreated(AnalyticsEventSchema):
    event_type = "foo.created"
    version = 1

    title_length: int
```

**2. Register every event of the file** in `__init__` of the plugin class:

```python
register_event_schemas(self, analytics)
```

Here `analytics` is the module, from `from sparkth.plugins.foo import analytics`. `register_event_schemas` is in
`sparkth.lib.analytics`. To register only one event, use `register_event_schema(self, FooCreated)`.

**3. Record it.** Add the event to a buffer and write the buffer in a background task, so that the request does not
wait for the analytics database:

```python
event_buffer = AnalyticsEventBuffer()
event_buffer.add(FooCreated(actor_id=str(user.id), title_length=len(title)))
background_tasks.add_task(event_buffer.flush)
```

`AnalyticsEventBuffer` is in `sparkth.lib.analytics`.

### Show the numbers

To show the numbers on an analytics page, a plugin needs three things:

| To add                             | Use                                                                | Notes                                                                                                                      |
|------------------------------------|--------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------|
| Totals for each day                | A continuous aggregate, a table that the database keeps up to date | Create it in a migration in `sparkth/migrations/analytics/`.                                                               |
| A route that returns them          | `read_rollup` from `sparkth.lib.analytics`                         | Check `ANALYTICS_READ` in place of `plugin.use`, and add `@platform_wide`. The route also goes in `UNGATED_PLUGIN_ROUTES`. |
| A number on the analytics overview | `register_summary_figure` from `sparkth.lib.analytics`             | Call it in `__init__` of the plugin class.                                                                                 |

`sparkth/plugins/compose/routes/analytics.py` and `sparkth/plugins/compose/analytics/reads.py` are an example of the
route and of the read.

## Translations (Optional)

Mark all text that users see, so that it can be translated. The
[translations guide](translations.md#translate-backend-text) explains how. A plugin keeps its translations in its own
`locale/` folder and tells Sparkth where that is:

```python
# sparkth/plugins/foo/__init__.py
from pathlib import Path

from sparkth.lib.i18n import LOCALE_DIRS

LOCALE_DIRS.add_item(Path(__file__).parent / "locale")
```

[Translate a plugin](translations.md#translate-a-plugin) has the commands that create the files in `locale/`.

## Adding Database Models (Optional)

**1. Add the table** as a SQLModel class. Put the plugin's name in front of the name of the table:

```python
# sparkth/plugins/foo/models.py
from sqlmodel import Field, SQLModel

from sparkth.lib.models import TimestampedModel


class FooNote(TimestampedModel, SQLModel, table=True):
    __tablename__ = "foo_notes"

    id: int | None = Field(default=None, primary_key=True)
    document_id: int = Field(foreign_key="documents.id", index=True)
    text: str
```

**2. Import the module in `plugin.py`,** or the migration does not see the table:

```python
import sparkth.plugins.foo.models  # noqa: F401
```

**3. Create the migration, check the new file, and apply it:**

```bash
uv run alembic revision --autogenerate -m "add foo notes"
make migrations
```

!!! warning "Never change a migration that already exists"
    It may have run on other servers. Create a new one for every change.

### Reacting to a deleted document

A document that a user uploads can be used by several plugins. When it is deleted, Sparkth only marks it as deleted, so
the rows of the plugin that point to it stay. To remove them, register a function on `DOCUMENT_DELETED`:

```python
# sparkth/plugins/foo/service.py
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.documents import Document
from sparkth.plugins.foo.models import FooNote


async def delete_notes(session: AsyncSession, document: Document) -> None:
    notes = await session.exec(select(FooNote).where(FooNote.document_id == document.id))
    for note in notes.all():
        await session.delete(note)
```

```python
DOCUMENT_DELETED.add_item(self, delete_notes)
```

The second line goes in `__init__` of the plugin class. Import `DOCUMENT_DELETED` from `sparkth.lib.documents`.

- Do not commit in the function. Sparkth saves its changes together with the deletion.
- If the function raises an exception, the document is not deleted.

## Extend another plugin

A plugin can add something to another plugin without either one importing the other's internal code. They meet at a
hook: one plugin adds an item to it, and the other reads the items and uses them. A new plugin can then join in with no
change to the plugin that reads the hook.

| The hook is for | It lives in               | Example                                                                                           |
|-----------------|---------------------------|---------------------------------------------------------------------------------------------------|
| One plugin      | The `lib/` of that plugin | `register_agent` in `sparkth/plugins/compose/lib/hooks.py`, for [Compose agents](#compose-agents) |
| Any plugin      | `sparkth/lib/`            | `register_content_contributor` in `sparkth/lib/content/hooks.py`, for content in an LMS course    |

### Add to an existing hook

For example, the Open edX plugin can put content from other plugins in a course. A plugin offers its content as a
content contributor, with one function for each LMS that it supports:

```python
# sparkth/plugins/foo/contributor.py
from sparkth.lib.content.hooks import ContentBlock, ContentContributor


async def build_openedx_block(course_id: str, option_id: str | None) -> ContentBlock:
    return ContentBlock("Introduction", "html")


FOO_CONTRIBUTOR = ContentContributor("foo", "An introduction page", {"openedx": build_openedx_block})
```

Then it registers the contributor in `__init__` of the plugin class:

```python
register_content_contributor(self, FOO_CONTRIBUTOR)
```

The Open edX plugin finds the contributor through the hook, calls the function under its own name, `openedx`, and adds
the result to the course. `sparkth/plugins/pxc/contributor.py` is a complete example, and the
[reference](../reference/plugins.md#content-contributor-hooks) describes every field.

### Let other plugins extend yours

Add a hook to the `lib/` of your plugin, with the type of the items it holds:

```python
# sparkth/plugins/foo/lib/hooks.py
from dataclasses import dataclass

from sparkth.lib.hooks import PluginHook


@dataclass(frozen=True)
class FooTemplate:
    title: str


FOO_TEMPLATES: PluginHook[FooTemplate] = PluginHook()
```

Another plugin, here called `bar`, adds its item with `FOO_TEMPLATES.add_item(self, FooTemplate("Bar"))`. Your plugin
reads them all with `FOO_TEMPLATES.iter_items()`, which returns each item with the plugin that added it.

- `PluginHook` holds one item for each plugin. Use `PluginCollectionHook` when a plugin can add several.
- The hook also returns the items of plugins that are turned off. Leave out the plugins in `disabled_plugin_names()`,
  from `sparkth.lib.plugins`.

## Compose agents

Compose is the AI assistant of Sparkth. If the plugin being developed should be accessible by this AI assistant, it
needs to define an agent for itself and add it to Compose's team of agents. A plugin has at most one agent:

```python
# sparkth/plugins/foo/agent.py
from sparkth.lib.assets import read_asset
from sparkth.lib.i18n import gettext_noop
from sparkth.plugins.compose.lib.hooks import Agent
from sparkth.plugins.foo.tools import FOO_TOOLS

FOO_AGENT = Agent(
    name="foo",
    title="Foo builder",
    description="Creates and changes foos.",
    prompt=read_asset(__file__, "prompt.md"),
    status=gettext_noop("Building your foo…"),
    tools=tuple(FOO_TOOLS),
)
```

Register it in `__init__` of the plugin class, with `register_agent` from `sparkth.plugins.compose.lib.hooks`:

```python
register_agent(self, FOO_AGENT)
```

| Field of `Agent`   | What it is                                                                                                                                          |
|--------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------|
| `name`             | Lowercase letters, digits and underscores. It cannot be the name of a tool or of another agent, or `compose`, `show_plan`, `drop_plan` or `refuse`. |
| `title`            | The heading of the agent in the instructions for the model.                                                                                         |
| `description`      | What the agent does. Compose reads it to decide which agent gets a message.                                                                         |
| `prompt`           | The instructions for the agent, from a file in `assets/`.                                                                                           |
| `status`           | What the user sees while the agent works.                                                                                                           |
| `tools`            | The tools the agent can call.                                                                                                                       |
| `structured_reply` | Optional. The agent returns data, not text, for the agents that work after it. See the [reference](../reference/plugins.md#compose-agent-hooks).    |

A tool that is only in `tools` works only in Compose. To offer it on the MCP server too, add it to `MCP_TOOLS`.

### How Compose uses agents

1. The user sends a message. Compose offers only the agents of plugins that are on for the user, and that the user has
   `plugin.use` for.
2. The **planner**, a part of Compose, reads the message and the description of every agent. It picks the agent that
   fits.
3. If the message needs several agents, the planner makes a plan and shows it to the user. The agents then work one
   after the other.
4. The agent does its work with its own tools. If it needs an answer from the user, it asks, and the next message goes
   straight back to it.
5. If a tool needs approval, Compose shows the call to the user. The tool runs only after the user chooses **Confirm**.

### What to put in the prompt

Write what only this agent needs:

- The steps of the work
- What to ask the user before the work starts
- When to use each tool
- Rules that only this agent has

Compose adds its own instructions around the prompt of every agent, so leave these out:

- The date and the language of the reply
- Which messages to refuse
- How to offer choices
- How to ask for approval of a tool
- How to report that the work is finished

With Claude Code, use the `sparkth-writing-system-prompts` skill to write the prompt.
`sparkth/plugins/canvas/agent.py` and `sparkth/plugins/canvas/assets/prompt.md` are an example.

## Complete Example

This `plugin.py` puts the parts of this page together:

```python
# sparkth/plugins/foo/plugin.py
import sparkth.plugins.foo.models  # noqa: F401
from sparkth.lib.analytics import register_event_schemas
from sparkth.lib.config.hooks import CONFIG_SCHEMAS
from sparkth.lib.content.hooks import register_content_contributor
from sparkth.lib.documents import DOCUMENT_DELETED
from sparkth.lib.exceptions.handlers import register_exception_handler
from sparkth.lib.frontend.hooks import (
    DISPLAY_INFO,
    FRONTEND_APPS,
    SIDEBAR_ENTRIES,
    DisplayInfo,
    FrontendApp,
    SidebarEntry,
)
from sparkth.lib.i18n import gettext_noop
from sparkth.lib.mcp.hooks import MCP_TOOLS
from sparkth.lib.plugins import SparkthPlugin
from sparkth.lib.routes import register_router
from sparkth.plugins.compose.lib.hooks import register_agent
from sparkth.plugins.foo import analytics
from sparkth.plugins.foo.agent import FOO_AGENT
from sparkth.plugins.foo.config import FooConfig
from sparkth.plugins.foo.constants import FOO_PLUGIN_NAME
from sparkth.plugins.foo.contributor import FOO_CONTRIBUTOR
from sparkth.plugins.foo.exceptions import FooLockedError
from sparkth.plugins.foo.routes import router
from sparkth.plugins.foo.service import delete_notes
from sparkth.plugins.foo.tools import FOO_TOOLS

register_exception_handler(FooLockedError, 409)


class FooPlugin(SparkthPlugin):
    """Keeps track of foos."""

    def __init__(self) -> None:
        super().__init__(FOO_PLUGIN_NAME)
        CONFIG_SCHEMAS.add_item(self, FooConfig)
        register_router(self, router)
        DISPLAY_INFO.add_item(self, DisplayInfo(gettext_noop("Foo"), gettext_noop("Keeps track of foos"), icon="plus"))
        SIDEBAR_ENTRIES.add_item(self, SidebarEntry(gettext_noop("Foo"), icon="plus", order=5))
        FRONTEND_APPS.add_item(self, FrontendApp())
        MCP_TOOLS.add_items(self, FOO_TOOLS)
        register_event_schemas(self, analytics)
        DOCUMENT_DELETED.add_item(self, delete_notes)
        register_content_contributor(self, FOO_CONTRIBUTOR)
        register_agent(self, FOO_AGENT)
```

## Testing

Put the tests in `sparkth/plugins/<plugin>/tests/`, and run them with:

```bash
make test.backend.pytest sparkth/plugins/foo
```

`sparkth/lib/testing.py` has what most plugin tests need:

| Name                     | What it does                                                                                                      |
|--------------------------|-------------------------------------------------------------------------------------------------------------------|
| `client`                 | Sends requests to the API.                                                                                        |
| `current_user`           | Signs in a user for `client`.                                                                                     |
| `default_user_roles`     | Gives that user the built-in roles, with `plugin.use` for every plugin. Without it, the routes answer with a 403. |
| `session`                | Opens the test database.                                                                                          |
| `restrict_plugin_use()`  | Takes `plugin.use` away from the user again, to test that a route answers with a 403.                             |
| `seed_plugin_settings()` | Saves settings for a user, to test a tool that reads them.                                                        |

To try the plugin by hand, start the server with `make backend.up.dev` and open `http://localhost:7727/docs`. Your
routes are in the list.

## Troubleshooting

| Problem                                   | What to check                                                                                   |
|-------------------------------------------|-------------------------------------------------------------------------------------------------|
| The plugin does not load                  | It is in `PLUGINS` in `sparkth/core/config.py`. If it is, look for the error in the server log. |
| A route answers with 403                  | The plugin is on for the user, and the user has `plugin.use` for it.                            |
| The route test fails for a new route      | The router checks `plugin.use`, or the route is in `UNGATED_PLUGIN_ROUTES`.                     |
| A tool says that the plugin is not set up | The user has saved the settings of the plugin.                                                  |
| The migration is empty                    | `plugin.py` imports the module with the models.                                                 |
| The plugin has no page or icon            | [Troubleshooting](frontend-plugins.md#troubleshooting) in the frontend guide.                   |

## Read next

- [Frontend plugin development](frontend-plugins.md): the other half of a plugin.
- [Permissions](permissions.md): how to declare permissions and check them.
- [Plugin authoring reference](../reference/plugins.md): every class and hook in detail.
- [Giving Context to Compose](compose-context.md): how agents get text from the user's documents.
