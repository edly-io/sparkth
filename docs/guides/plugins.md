# Sparkth Plugin Guide

Quick guide for creating Sparkth plugins with API routes and MCP tools.


## Plugin Config Definition
Define a config class for the plugin that must inherit from `sparkth.lib.plugins:PluginConfig`

```python
# sparkth/plugins/myappplugin/config.py
from pydantic import Field
from sparkth.lib.plugins import PluginConfig


class MyAppPluginConfig(PluginConfig):
    config_field: str = Field(..., description="...")

    # define additional fields as required
```

### LLM-Aware Plugins

If your plugin lets users pick an AI model to power some feature (e.g. answer synthesis, content generation), add `llm_config_id` and `llm_model_override` to the config class. These two fields work as a pair: `llm_config_id` points to one of the user's saved LLM configurations (provider + API key), and `llm_model_override` lets them swap in a different model from the same provider without creating a new configuration.

```python
# sparkth/plugins/myappplugin/config.py
from pydantic import Field
from sparkth.lib.plugins import PluginConfig


class MyAppPluginConfig(PluginConfig):
    llm_config_id: int | None = Field(
        default=None,
        description="ID of an LLMConfig row for AI features. None disables AI.",
    )
    llm_model_override: str | None = Field(
        default=None,
        description="Override the model from the selected LLMConfig. None uses the config's model.",
    )
```

On its own, these are plain optional integers and strings — Pydantic only checks the types. Cross-field validation (does `llm_config_id` actually belong to this user? is `llm_model_override` a valid model for the linked provider?) requires a config adapter, described in the [Plugin Config Adapters](#plugin-config-adapters-llm-aware-plugins) section below.

Valid `llm_model_override` values must be a legal model for the linked `LLMConfig`'s provider. The single source of truth is `PROVIDER_MODELS` in `sparkth/llm/providers.py`.


### LMS Plugins: Tools Without Credentials

An LMS tool reads the caller's saved settings itself with `load_plugin_config`, described in
[Reading the caller's stored settings](#reading-the-callers-stored-settings), and raises
`PluginNotConfiguredError` when there are none.

An LMS plugin ships a zero-argument `<prefix>check_settings` tool (e.g. `mylms_check_settings`) that
calls the LMS with the stored settings. Its docstring is the tool description the model reads, so it
carries the LMS's rules: call the tool to learn whether the LMS is set up, and never ask the user for
credentials or accept them in the chat. When there are no settings, the `PluginNotConfiguredError`
message tells the model to send the user to the Settings page.

### Secret fields

Mark a credential with `json_schema_extra=secret()`, or `secret(ConfigWidget.TEXTAREA)` for a multi-line one.
Sparkth stores every user's plugin config encrypted, and the `plugins` API never returns a secret field: it
lists the stored ones in `secrets_set` instead. The settings form shows a stored secret as dots with a **Replace**
action, and a save that leaves it out keeps the stored value.

Mark an API key or token with `secret(masked=True)`: the API also returns it masked (`****2345`) in
`masked_secrets`, and the plugin's row on the settings page shows it, like an AI key. Leave a password unmasked.

## Register the plugin configuration class

Register a Pydantic configuration class when your plugin has user-configurable settings that the system
should validate and normalize, and always for LMS plugins, whose tools load it with
`load_plugin_config`. Plugins with no user-facing configuration can skip this entirely.

When you do register one, contribute your config class to the `CONFIG_SCHEMAS` hook from your plugin's `__init__`, right after calling `super().__init__(...)`. The system resolves config classes by the plugin's _declared_ name (the value you pass to `super().__init__()`, see [Plugin Names](#plugin-names) below), so no name string is needed at the call site.

```python
# sparkth/plugins/myappplugin/plugin.py

from sparkth.plugins.myappplugin.config import MyAppPluginConfig
from sparkth.lib.config.hooks import CONFIG_SCHEMAS
from sparkth.lib.plugins import SparkthPlugin


class MyAppPlugin(SparkthPlugin):
    def __init__(self) -> None:
        super().__init__("myapp")
        CONFIG_SCHEMAS.add_item(self, MyAppPluginConfig)
```


## Plugin Config Adapters (LLM-Aware Plugins)

If your plugin config includes `llm_config_id` and `llm_model_override`, register a config adapter so the system validates them at write time and resolves them for the frontend at read time. Without an adapter the fields are stored as plain values with no cross-field checks.

### What the adapter does

`LLMConfigAdapter` (import from `sparkth.lib.llm`) hooks into the config pipeline via three
methods — `preprocess_config` (validates on save), `postprocess_config` (resolves read-only
fields for the frontend), and `sync_cache` (a no-op override point for cache invalidation).
See the [`LLMConfigAdapter` reference](../reference/lib.md#llm) for the exact signatures and
behaviour.

### Adding an adapter for your plugin

For the default behaviour — LLM config ownership check plus model override validation —
register `LLMConfigAdapter` itself in your plugin's `__init__`, alongside the config schema.
There is no adapter class to write:

```python
# sparkth/plugins/myappplugin/plugin.py
from sparkth.lib.config.hooks import CONFIG_ADAPTERS, CONFIG_SCHEMAS
from sparkth.lib.llm import LLMConfigAdapter
from sparkth.lib.plugins import SparkthPlugin

from sparkth.plugins.myappplugin.config import MyAppPluginConfig


class MyAppPlugin(SparkthPlugin):
    def __init__(self) -> None:
        super().__init__("myapp")
        CONFIG_SCHEMAS.add_item(self, MyAppPluginConfig)
        CONFIG_ADAPTERS.add_item(self, LLMConfigAdapter())
```

That's it. `preprocess_config` and `postprocess_config` are now wired in automatically for every POST and PUT to your plugin's config endpoint.

Subclass only when you need to change that behaviour — see
[Overriding adapter methods](#overriding-adapter-methods) below. A subclass that only says
`pass` adds a file and an import without changing anything, and the base class is what the
config pipeline calls either way.

### Overriding adapter methods

Override a method when the default behaviour isn't enough. Always call `super()` first in `preprocess_config` and `postprocess_config` so the base LLM validation still runs.

**Custom preprocessing** — validate an extra field before saving:

```python
from typing import Any
from sqlmodel.ext.asyncio.session import AsyncSession
from sparkth.lib.llm import LLMConfigAdapter


class MyAppPluginConfigAdapter(LLMConfigAdapter):
    async def preprocess_config(
        self,
        *,
        session: AsyncSession,
        user_id: int,
        incoming_config: dict[str, Any],
    ) -> dict[str, Any]:
        result = await super().preprocess_config(
            session=session,
            user_id=user_id,
            incoming_config=incoming_config,
        )
        if result.get("webhook_url") and not result["webhook_url"].startswith("https://"):
            raise ValueError("webhook_url must use HTTPS.")
        return result
```

**Custom postprocessing** — attach extra derived fields to the response:

```python
class MyAppPluginConfigAdapter(LLMConfigAdapter):
    async def postprocess_config(
        self,
        *,
        session: AsyncSession,
        user_id: int,
        stored_config: dict[str, Any],
    ) -> dict[str, Any]:
        result = await super().postprocess_config(
            session=session,
            user_id=user_id,
            stored_config=stored_config,
        )
        result["some_derived_field"] = compute_something(result)
        return result
```

**Cache invalidation** — clear a Redis key when config is updated:

```python
from sparkth.lib.cache import get_cache_service
from sparkth.lib.settings import get_settings


class MyAppPluginConfigAdapter(LLMConfigAdapter):
    async def sync_cache(
        self,
        *,
        session: AsyncSession,
        user_id: int,
        stored_config: dict[str, Any],
    ) -> None:
        settings = get_settings()
        cache = get_cache_service(settings.REDIS_URL, settings.REDIS_KEY_TTL)
        await cache.delete(cache.make_key("myappplugin", str(user_id)))
```


## Plugin Names

Every plugin **declares its own name explicitly** by passing it positionally to `super().__init__()`. Nothing is derived from the class name, and renaming the class never changes the plugin's identity:

```python
class MyAppPlugin(SparkthPlugin):
    def __init__(self) -> None:
        super().__init__("myapp")
```

The name must be a kebab-case slug (lowercase letters, digits, single hyphens: `PLUGIN_NAME_PATTERN` in `sparkth/core/plugins/constants.py`); `super().__init__()` raises `ValueError` otherwise. It appears in URLs (`/api/v1/<name>`, `/dashboard/<name>`), keys the plugin's database row, and is what every hook lookup (`CONFIG_SCHEMAS`, `CONFIG_ADAPTERS`, the frontend metadata hooks) resolves by, so treat it as permanent once released.

The loader (`sparkth/core/plugins/loader.py`) constructs every plugin as `plugin_class()` with no arguments and indexes it under the declared name. A plugin that declares a name already taken by another plugin is skipped with an error in the logs.


## Basic Plugin Structure

A plugin contributes its capabilities from its `__init__`:
routes via `register_router`, MCP tools to `MCP_TOOLS`, a config schema to `CONFIG_SCHEMAS`, frontend metadata to `DISPLAY_INFO` / `SIDEBAR_ENTRIES` / `FRONTEND_APPS` and analytics event schemas via `register_event_schema` / `register_event_schemas`. It declares permissions (`Permission.create`), scope kinds (`PermissionScope.create` / `ObjectlessPermissionScope.create`) and exception→HTTP mappings (`register_exception_handler`) at module level in `plugin.py` instead (a permission or scope kind may live in a module the plugin's routes import when they need the constant, since routes cannot import from `plugin.py`): a second registration of the same name or exception type raises `ValueError`, and the plugin class is constructed more than once (by the loader and by the plugin's own tests). Bind each permission and scope kind to a constant.

```python
# sparkth/plugins/myappplugin/plugin.py
from fastapi import APIRouter, Depends

from sparkth.plugins.myappplugin.config import MyAppPluginConfig
from sparkth.lib.analytics import AnalyticsEventSchema, register_event_schema
from sparkth.lib.config.hooks import CONFIG_SCHEMAS
from sparkth.lib.mcp.hooks import MCP_TOOLS, Tool
from sparkth.lib.i18n import gettext_noop
from sparkth.lib.permissions import PLUGIN_USE, Permission
from sparkth.lib.permissions.scopes import GLOBAL, PLUGIN
from sparkth.lib.routes import register_router
from sparkth.lib.plugins import SparkthPlugin

# Create router outside the class; every route on it requires `plugin.use` for this plugin
router = APIRouter(dependencies=[Depends(PLUGIN_USE.require_for_object(PLUGIN, "my-app"))])

MYAPP_PROCESS = Permission.create(
    "myapp.process",
    gettext_noop("Process data"),
    gettext_noop("Run My App on the data you give it."),
    gettext_noop("My App"),
    # the scopes it can be granted at
    (GLOBAL,),
)


@router.get("/")
async def get_data():
    return {"message": "Hello from my plugin"}


# An analytics event this plugin emits. `event_type` MUST be namespaced under the
# plugin name; `version` lets the payload evolve without breaking older producers.
class MyAppDataProcessed(AnalyticsEventSchema):
    event_type = "myappplugin.data_processed"
    version = 1

    input_length: int


# Plugin class
class MyAppPlugin(SparkthPlugin):
    def __init__(self) -> None:
        super().__init__("myapp")  # the plugin declares its own name
        CONFIG_SCHEMAS.add_item(self, MyAppPluginConfig)
        register_router(self, router)
        MCP_TOOLS.add_item(self, Tool(process_data, category="utilities"))
        register_event_schema(self, MyAppDataProcessed)


async def process_data(input: str) -> str:
    """Process some input and return the result."""
    return f"Processed: {input}"
```

Scope kinds register the same way, through `PermissionScope.create("course", parent=...)` (or `ObjectlessPermissionScope.create(...)` for a singleton scope) — the scope classes come from `sparkth.lib.permissions.scopes`. See the [permissions guide](permissions.md) for how scope hierarchy and assignments work.

Analytics event schemas register through `register_event_schema(self, MyEvent)`: define an `AnalyticsEventSchema` subclass (from `sparkth.lib.analytics`) declaring its own `event_type` and `version`, then register it from `__init__`. Once a plugin keeps its schemas in an `analytics` module of its own, register the module instead — `register_event_schemas(self, analytics)` picks up every `AnalyticsEventSchema` subclass *defined in* it, so adding an event is one edit in one file rather than a class plus a line in `plugin.py` that is easy to forget. It selects by base class, not by name: seam classes sharing the module, and schemas the module imports from elsewhere, are left alone. Each schema still goes through `register_event_schema`, so the guards below apply either way. The `event_type` **must** be namespaced under the plugin's name (`"myappplugin.data_processed"`), or registration raises `EventNamespaceError` at import; a second class claiming the same `(event_type, version)` raises `DuplicateEventTypeError`. Emit a registered event server-side with `emit_event` (also from `sparkth.lib.analytics`) — it opens its own analytics session so you need no session plumbing. It catches nothing: a failed analytics write propagates to the caller rather than being silently hidden. Emit from a background task so that failure surfaces in the logs without affecting the request being measured. Reach for the lower-level `ingest_event` when the caller already holds an analytics session. What to record, what a payload may carry, and which seam can safely emit are in the [analytics events guide](analytics-events.md).

To read analytics back, call `read_rollup` (from `sparkth.lib.analytics`) with the continuous
aggregate's name, the event types it counts, its count column and its grouping columns as `dims` —
each mapped to the payload key it comes from, either one key for every event type or a
per-event-type mapping. No SQL: on PostgreSQL it reads the aggregate, on SQLite it computes the same
rows from `raw_events`, so `dims` must match the aggregate's definition. To also total a payload
value per group, pass `sums` (output column → payload key); on PostgreSQL the aggregate needs a
column of that output name summing the key. Take the range as
`Annotated[RangeQuery, Query()]`, gate the route with
`Depends(ANALYTICS_READ.require_for_object(PLUGIN, "<plugin-name>"))` (`ANALYTICS_READ` from
`sparkth.lib.permissions`, `PLUGIN` from `sparkth.lib.permissions.scopes`; a `global` grant also passes) and read on
`get_analytics_session` (`sparkth.lib.db`). The aggregate's DDL still goes in the analytics
migration lineage (`sparkth/migrations/analytics/`). The compose plugin's `analytics/reads.py` is a
worked example. To put a headline figure on the analytics Overview, build a `SummaryFigure` at
module level (a plugin-prefixed `key`, a `gettext_noop` label, an async `count(session, from_, to)`
and the `view` it links to) and register it from `__init__` with
`register_summary_figure(self, figure)`. The Overview shows it to every viewer holding
`analytics.read` at `global` while the plugin is installed, whatever the plugin switches say. Mark the plugin's
analytics read routes `@platform_wide` (see [Who can reach plugin routes?](#who-can-reach-plugin-routes))
so they answer the same way.

### Where do plugin routes get mounted?

`register_router` mounts the router at `/api/v1/<plugin-name>` automatically, using
the plugin instance's declared name. The router above is reachable at
`http://localhost:7727/api/v1/myapp/`.

### Gating plugin routes on `plugin.use`

A plugin gates its own routes: build the dependency once with
`PLUGIN_USE.require_for_object(PLUGIN, "<plugin-name>")` (`PLUGIN_USE` from `sparkth.lib.permissions`,
`PLUGIN` from `sparkth.lib.permissions.scopes`) and pass it as `dependencies=[Depends(...)]` on the
router, or on each route that needs it. A caller without `plugin.use` for the plugin (a `global` grant
also passes) is answered `403` before the handler runs.

A route called without a Sparkth user login declares no gate: an OAuth callback, a signed webhook, a
launch-token route or a WebSocket. Authenticate such a route the way it needs (signed state, request
signature, launch token). An analytics read, which `analytics.read` gates instead (see above), is listed
the same way. Add it to `UNGATED_PLUGIN_ROUTES` in `tests/core/test_plugin_route_gates.py`
with the reason, keyed by method and path template (`"WEBSOCKET"` as the method for a WebSocket). That
test calls every other plugin route with no grant and fails on any that is not denied on `plugin.use` at
`plugin:<name>`, and on any listed route that no longer exists.

### Who can reach plugin routes?

Every route you register is gated by `PluginAccessMiddleware`. A request from a caller who
has turned your plugin off in their settings — or a request to a plugin disabled
system-wide — is answered with `403` before it reaches your handler, so a handler never has
to check plugin access itself.

Those are a plugin's two switches. A user flips their own in Settings; a holder of `plugin.manage`
flips the system-wide one with `PATCH /api/v1/plugins/{plugin_name}/system`. Every plugin response
reports them as `enabled` (the caller's own preference) and `system_enabled` (the switch that
applies to everyone).

A route that serves platform-wide data, such as an analytics read, opts out with
`@platform_wide` from `sparkth.lib.routes`, placed below the route decorator. The gate lets it
through whatever either switch says; its own dependencies, such as a permission, still apply.

The gate identifies the caller from the request's bearer token. A request carrying no
readable token passes straight through it: a per-user preference is meaningless without a
user, so endpoints that are called by someone other than a logged-in user — an OAuth
callback, an inbound webhook — keep working. Those endpoints are reachable regardless of
anyone's plugin settings, so authenticate them the way you would any other public endpoint
(a signed state parameter, a request signature) rather than relying on the gate.

That applies to the system-wide switch too: disabling a plugin turns its endpoints off for
every *identified* caller, but its unauthenticated endpoints stay reachable, because the
gate has no caller to check them against. Treat "disabled" as a per-caller answer, not as a
kill switch for the plugin's HTTP surface.

### Who can reach plugin MCP tools?

Your plugin's tools are gated on `/ai/mcp` by `PluginToolAccessMiddleware`
(`sparkth/mcp/access.py`), the MCP counterpart to the route gate above. Disabling a plugin
system-wide stops its tools being called and drops them from the advertised tool listing;
tools registered directly on the server belong to no plugin and are never gated.

The gate resolves the owning plugin from a name `register_plugin_tools` stamps onto each
tool at registration, and reads `Plugin.enabled` on every call — so disabling a plugin
takes effect immediately, with no restart, and re-enabling one brings its tools back the
same way.

One limit is worth knowing before you rely on it. The gate is **system-wide only**: `/ai/mcp`
carries no authenticated caller, so there is no user whose per-user preference could be
checked. A user who turns your plugin off in their settings can still call its tools over MCP;
only an administrator disabling the plugin outright stops them.

MCP is not the only tool door. Compose applies both switches for the requesting user on every
turn: a plugin switched off system-wide or by that user has no agent offered. Only `/ai/mcp`
stays system-wide.

Compose also leaves out the agent of a plugin the requesting user does not hold `plugin.use` at
(a `global` grant covers every plugin). Your plugin checks nothing for this.

Because `/ai/mcp` has no per-user switch, a tool that must not run for a particular caller
over MCP has to enforce that inside the tool.

## Frontend Metadata

The backend is the single source of truth for what the frontend shows about a plugin. Declare it through three per-concern hooks from `sparkth.lib.frontend.hooks`, registered in `__init__` like every other hook. Human-facing names are passed positionally:

```python
from sparkth.lib.frontend.hooks import (
    DISPLAY_INFO,
    FRONTEND_APPS,
    SIDEBAR_ENTRIES,
    DisplayInfo,
    FrontendApp,
    SidebarEntry,
)


class MyAppPlugin(SparkthPlugin):
    def __init__(self) -> None:
        super().__init__("myapp")
        DISPLAY_INFO.add_item(self, DisplayInfo("My App", "What the plugin does, in one line", icon="sparkles"))
        SIDEBAR_ENTRIES.add_item(self, SidebarEntry("My App", icon="sparkles", order=5))
        FRONTEND_APPS.add_item(self, FrontendApp())
```

What each hook carries, which of them are optional, and how the declarations reach the frontend live in the [frontend metadata hooks reference](../reference/plugins.md#frontend-metadata-hooks), generated from the module docstrings.

A `FRONTEND_APPS` declaration needs the plugin's frontend folder, `frontend/plugins/<pluginname>/`, whose page the
frontend builds on its own (see the [frontend plugin guide](frontend-plugins.md)).

### Rendering plugin exceptions as HTTP responses

A plugin's domain exceptions stay HTTP-agnostic (plain `Exception` subclasses). To control
how one renders as an HTTP response, map it to a status at module level in `plugin.py` — the
mapping is wired onto the app at startup:

```python
from sparkth.lib.exceptions.handlers import register_exception_handler


class MyAppError(Exception):
    """Raised when the plugin cannot process a request."""


# at module level in plugin.py:
register_exception_handler(MyAppError, 409)
```

Now any route that raises `MyAppError` returns `409` with `{"detail": str(exc)}` — no
per-route `try/except`. A mapping on a base exception also catches its subclasses. An optional
third argument adds response headers, such as the CORS headers a cross-origin caller needs to
read the error.

## Calling plugin routes from another origin (Optional)

Sparkth's own frontend is same-origin, so most plugins need nothing here. A plugin whose browser
client is served from another origin, such as a frontend embedded in an LMS, contributes the
origins it trusts. Sparkth then answers cross-origin requests from those origins. A request from
any other origin reaches the route untouched, so a route that sets its own cross-origin headers
keeps working:

```python
from sparkth.lib.cors import CORS_ORIGIN_SOURCES


async def get_my_origins() -> set[str]:
    """Return the origins the plugin's browser client is served from."""
    return {"https://apps.example.com"}


class MyPlugin(SparkthPlugin):
    def __init__(self) -> None:
        super().__init__("my-plugin")
        CORS_ORIGIN_SOURCES.add_item(self, get_my_origins)
```

The source is asked on a cross-origin request and its answer is reused for a minute. Call
`invalidate_allowed_origins()` from `sparkth.lib.cors` after changing what it returns. That
reaches the running process only, so other workers pick the change up within the minute.
Credentials are off: send the Sparkth token in the `Authorization` header.

## Command-line commands (Optional)

A plugin contributes a [Typer](https://typer.tiangolo.com/) command group, and its commands run
under the plugin's name:

```python
import typer

from sparkth.lib.cli import PLUGIN_CLI_APPS

app = typer.Typer(help="My plugin commands")


@app.command("do-something")
def do_something() -> None:
    """Do something an operator needs."""


class MyPlugin(SparkthPlugin):
    def __init__(self) -> None:
        super().__init__("my-plugin")
        PLUGIN_CLI_APPS.add_item(self, app)
```

```bash
make cli -- my-plugin do-something
```

## Translations (Optional)

User-facing strings are marked with `_()` / `lazy_gettext()` from `sparkth.lib.i18n`. A
plugin owns its catalogs: core extraction ignores `sparkth/plugins/`, so a plugin that
marks strings ships the `.po` files under its own `locale/` directory and registers that
directory on the `LOCALE_DIRS` hook from its `__init__`, like every other hook:

```python
from sparkth.lib.i18n import LOCALE_DIRS

LOCALE_DIRS.add_item(Path(__file__).parent / "locale")
```

For an in-tree plugin, create the `locale/` directory and the `i18n.*` Make targets pick
it up automatically (`make i18n.extract` writes its `messages.pot`, `make i18n.init -- <lang>`
creates its per-language catalogs, and so on); the containment is enforced by
`tests/core/i18n/test_catalog_containment.py`. See the
[translations guide](translations.md).

## Register in core/config.py
```python
PLUGINS = [
    "sparkth.plugins.canvas.plugin:CanvasPlugin",
    "sparkth.plugins.openedx.plugin:OpenEdxPlugin",
    "sparkth.plugins.moodle.plugin:MoodlePlugin",
    # add your plugin here
]
```

Format: `"path.to.module:ClassName"`

## Adding Database Models (Optional)

Define your models as `table=True` SQLModel classes and import them at the top
of your plugin module. Importing the module registers the tables in
`SQLModel.metadata`, which is all Alembic autogenerate needs — there is no
separate registration step.

```python
# Importing the model registers its table in SQLModel.metadata for Alembic.
from sparkth.plugins.my_app.models import MyModel  # noqa: F401


class MyAppPlugin(SparkthPlugin):
    def __init__(self) -> None:
        super().__init__("myapp")
        CONFIG_SCHEMAS.add_item(self, MyAppPluginConfig)
        register_router(self, router)
```

Then create migration:
```bash
alembic revision --autogenerate -m "my_plugin_add_model"
alembic upgrade head
```

## MCP Tools

A tool is a plugin method registered with the `MCP_TOOLS` hook via a `Tool`
(`sparkth/lib/mcp/hooks.py`). The tool's **name** is the method name, its **description**
is the method's docstring, and its input schema is auto-generated from the signature.
Register each tool in `__init__`; pass an optional `category` to group it.
Pass `approval_required=True` for a tool whose calls should wait for a person's approval, such as one
that creates a course or deletes content. The MCP server runs a marked tool like any other.

```python
class MyAppPlugin(SparkthPlugin):
    def __init__(self) -> None:
        super().__init__("myapp")
        MCP_TOOLS.add_item(self, Tool(my_tool, category="my-category"))


async def my_tool(param1: str, param2: int = 0) -> dict:
    """One-line summary the LLM sees as the tool description.

    Args:
        param1: First parameter
        param2: Optional parameter
    """
    return {"result": f"{param1}-{param2}"}
```

When a plugin has many tools, register them with a loop:

```python
tools: list[tuple[Callable[..., Any], str]] = [
    (my_tool, "my-category"),
    (other_tool, "my-category"),
]
for handler, category in tools:
    MCP_TOOLS.add_item(self, Tool(handler, category=category))
```

### Declaring your own audit events

A plugin that changes security-relevant state outside a tool (such as connecting a
third-party account) declares its own audit events in a module of its own, under a category
named after the plugin (`googledrive.connected`, `slack.disconnected`), registers them on
`AUDIT_EVENTS` from `sparkth.lib.audit.hooks`. The classes register when the code that
records them imports the module, so no side-effect import is needed.
The audit events guide (`docs/guides/audit-events.md`) covers what a snapshot may carry, which
transaction to record in, and how to test it.

### Telling the agent a tool failed

A tool that turns work down on purpose raises `ToolFailure` from `sparkth.lib.mcp.exceptions`, or a
subclass of it, with a message written for the agent: what was wrong with what it submitted and
what to change. An agent that runs the tool reads that message and can try again.

```python
from sparkth.lib.mcp.exceptions import ToolFailure


class MyAppBuildRejected(ToolFailure):
    """The item the agent submitted can't be built as it is."""


raise MyAppBuildRejected("The quiz has no questions. Add at least one and build it again.")
```

Any other exception is treated as unplanned: the agent is told only that the tool failed, and the
cause goes to the log. An agent may repeat what it reads to the author, so keep paths, stack traces
and stored values out of a `ToolFailure` message.

### Tool executions are audited

`Tool` wraps the handler with `sparkth.lib.audit.audited_tool` at
construction: every execution, on every surface (the MCP server, chat, RAG),
records a `tool.invoked` event *before* the handler runs and a
`tool.completed` or `tool.failed` event after. Handlers must be `async`; the
wrapper rejects a sync handler with a `TypeError` at construction. The write
is fail-closed: if the invocation record cannot be committed, the tool call
is refused with `sparkth.lib.audit.exceptions.AuditCaptureError`. Tool
arguments are redacted before persistence (any `auth` payload and secret-named
keys like `token` or `password` are replaced wholesale), and exception
messages recorded on failure are scrubbed of secret-keyed values and length
bounded, but do not put secrets or free-text PII in argument names or values
that redaction cannot recognize. Handlers need no audit code of their own.
What else to record in the audit trail, and how, is in the
[audit events guide](audit-events.md).

### Who is calling a tool

A handler that acts for a user calls `current_user_id()` from `sparkth.lib.auth`. It never
takes a user id argument, because the model writes tool arguments and could name anyone.

The id is bound for every REST request that resolves `get_current_user`, including chat turns
and the tools they run. On `/ai/mcp` nothing is bound, so the call raises
`NoAuthenticatedUser` (`sparkth.lib.exceptions.auth`) and the MCP client sees a tool error.

### Reading the caller's stored settings

A tool that needs the caller's stored plugin settings calls `load_plugin_config` from
`sparkth.lib.plugins` with its plugin name and config class:

```python
config = await load_plugin_config("canvas", CanvasConfig)
```

It never takes those settings as arguments, because the model writes tool arguments and could
send anything. The settings come from the row the bound user saved on the Settings page.

It raises `PluginNotConfiguredError` (`sparkth.lib.plugins`) when the user has saved no settings
(no row, or an empty config), and `PluginConfigInvalidError` when the saved settings no longer
validate. A tool lets either propagate, and the model sees its message, which tells the user to add
or to update their settings on the Settings page. For invalid settings, only the names of the
failing fields are logged, never their values.

It raises `NoAuthenticatedUser` where no user is bound, before any database work.

## Content contributors

A *content contributor* lets a plugin that owns content (e.g. a course-generation plugin)
hand off one piece of it to a plugin that publishes to an LMS, without either plugin importing
the other. The owning plugin registers a `ContentContributor` — a name, a human-facing
description, and a map of builders — with `register_content_contributor(self, contributor)` from
`sparkth.lib.content.hooks`. A publishing plugin resolves a contributor **by name** and awaits
the builder registered under its own plugin name to get back the `ContentBlock` to create.
A builder is awaited with the destination course id and the chosen option's id. The option id
is `None` only for a contributor that offers no options: a publishing plugin refuses to build
for a contributor that offers options until one is chosen, so nothing is placed by default.

The hook is keyed by the registering plugin, one contributor per plugin. A publishing tool offers
and builds a contributor only while that plugin is on for the caller and the caller holds
`plugin.use` at it; any other contributor is neither listed nor built. Read the contributors a
caller may use with `enabled_content_contributors()` from `sparkth.lib.content.hooks`, or one by
name with `enabled_content_contributor(name)`. It raises `UnknownContentContributorError` for a name
nobody registered, `ContentContributorUnavailableError` when the plugin is switched off and
`ContentContributorNotPermittedError` when the caller may not use the plugin, all from
`sparkth.lib.content.exceptions`. Resolving by name a contributor the caller may not use records
one `permission.denied` audit event; listing records none. With no authenticated caller, only the
system-wide switch applies.

`builders` is keyed by the publishing plugin's registered name, so its keys are the LMSes a
contributor targets. `openedx` is the one shipped publisher. Register one builder per LMS you
can produce a block for; a publishing plugin skips any contributor that has no builder for it,
so a misspelled key reads as "does not target that LMS".

A `ContentBlock` carries a `title`, a `kind` and `attributes`. Only `title` means the same
thing everywhere: `kind` and `attributes` are interpreted by the publishing plugin, so
`sparkth/lib` never needs to know about any particular LMS. Open edX reads `kind` as the XBlock
category and `attributes` as a dict of XBlock metadata.

`list_options` is an optional async function that returns `ContentOption(id, label)` items, the
choices an author picks between. A publishing tool lists them and passes the chosen `id` back
to the builder as `option_id`. With `list_options` left `None`, a publishing tool refuses any
option id. Options that depend on the caller read the caller with
`sparkth.lib.auth.current_user_id()`. The builder must re-check the chosen id and never trust that
it came from the list. `list_options` and the builders must be module-level functions, because
equality is what lets each construction of a plugin register its contributor again.

```python
# sparkth/plugins/myappplugin/plugin.py
from sparkth.lib.content.exceptions import ContentBuildError
from sparkth.lib.content.hooks import ContentBlock, ContentContributor, ContentOption, register_content_contributor

TEMPLATES = {"intro": "Introduction", "recap": "Recap"}


async def list_my_options() -> list[ContentOption]:
    return [ContentOption(key, label) for key, label in TEMPLATES.items()]


async def build_my_openedx_block(course_id: str, option_id: str | None) -> ContentBlock:
    template = option_id or "intro"
    if template not in TEMPLATES:
        raise ContentBuildError(f"Unknown template: {template}")
    return ContentBlock(TEMPLATES[template], "my-category", {"course": course_id, "template": template})


class MyAppPlugin(SparkthPlugin):
    def __init__(self) -> None:
        super().__init__("myapp")
        register_content_contributor(
            self,
            ContentContributor("myapp", "What this contributes", {"openedx": build_my_openedx_block}, list_my_options),
        )
```

Register through `register_content_contributor`, not `LMS_CONTENT_CONTRIBUTORS.add_item`. A
plugin is constructed more than once in one process — the loader builds it, and its own tests
build their own instances — so each construction registers the same contributor again. The
helper accepts an equal contributor from a plugin of the same name, and raises
`DuplicateContentContributorError` when a contributor claims a registered name with a different
value or from a different plugin, which is the collision worth failing on.

If a builder cannot produce its block, it reports that by raising
`sparkth.lib.content.exceptions.ContentBuildError` — not by returning a placeholder block or
letting some other exception escape. A publishing tool catches it and reports the failure
through its own error contract instead of letting it propagate unguarded.

`callback` is an optional async function a contributor passes after `list_options`. A publishing
tool awaits it with the chosen option's id, for example so the contributor can record that its
content landed in a course. The tool awaits it once the LMS has created the block and before it
writes the block's attributes, so a block the LMS refuses is never reported. A block whose
attribute write then fails still counts as placed. If `callback` cannot
record the placement, it raises
`sparkth.lib.content.exceptions.ContentPlacementError`. The publishing tool then leaves the
block's attributes unwritten and reports the block's locator, so the block points at nothing and
the caller can delete it. Like the builders, `callback` must be a module-level function.

## Compose agents

An *agent* does one kind of work for Compose, such as designing a course. A plugin contributes one
by registering an `Agent` with `register_agent` from `sparkth.plugins.compose.lib.hooks`, as Compose's
`lib` package is the only part of Compose another plugin may import. A plugin registers one agent,
from its `__init__`, keyed by the plugin instance.

An `Agent` has seven fields:

- `name` identifies the agent: lowercase letters, digits and underscores, starting with a letter.
  `compose`, `show_plan`, `drop_plan` and `refuse` are reserved.
- `title` is the heading the agent appears under, both in the system prompt and in the planner's
  list.
- `description` is the text the planner reads to decide whether a message is this agent's.
- `prompt` is inserted into the system prompt as written, so a brace in it needs no escaping. Keep it in the plugin's
  `assets/` as `<name>.md`, written as the `sparkth-writing-system-prompts` skill describes, and load it with
  `read_asset(__file__, "<name>.md")` from `sparkth.lib.assets`.
- `status` is the short line the author reads while the agent works, such as "Building your
  activity…". Mark it with `gettext_noop` and translate it in the plugin's catalogs; Compose shows
  it in the author's language.
- `tools` are the `Tool`s the agent runs, built like the ones for `MCP_TOOLS`. A tool given only
  to the agent is private to it: no MCP client sees it. To offer a tool on the MCP server as well,
  add the same `Tool` to `MCP_TOOLS`. Agents compare without their tools, so a plugin may build
  them in its `__init__`.
- `structured_reply`, optional, makes the agent reply with data for later steps instead of text
  for the author. It's an `AgentStructuredReply(schema)`: `schema` is the pydantic model the agent's
  reply must fit. Compose decides what a reply of each shape becomes. A selection of document sections
  joins the conversation's context, and the planner reads a summary of it. The author never sees the
  agent's own text, only its tool calls. When the agent ends without a reply of that shape, the step
  returns nothing.

Keep the plugin's tools in a list in `tools.py`, define the agent in `agent.py`, and register both from
`plugin.py`. For example:

```python
# sparkth/plugins/myappplugin/tools.py
from sparkth.lib.mcp.hooks import Tool


async def my_app_build(title: str) -> str:
    """Build a My App item and return its id."""
    ...


MY_APP_TOOLS = [Tool(my_app_build)]
```

```python
# sparkth/plugins/myappplugin/agent.py
from sparkth.lib.i18n import gettext_noop
from sparkth.plugins.compose.lib.hooks import Agent
from sparkth.plugins.myappplugin.tools import MY_APP_TOOLS

MY_APP_AGENT = Agent(
    "my_app",
    "My App builder",
    "Requests to build or change things in My App.",
    "Ask which My App item the author wants, then build it with the My App tools.",
    gettext_noop("Building your My App item…"),
    tools=tuple(MY_APP_TOOLS),
)
```

```python
# sparkth/plugins/myappplugin/plugin.py
from sparkth.lib.mcp.hooks import MCP_TOOLS
from sparkth.lib.plugins import SparkthPlugin
from sparkth.plugins.compose.lib.hooks import register_agent
from sparkth.plugins.myappplugin.agent import MY_APP_AGENT
from sparkth.plugins.myappplugin.tools import MY_APP_TOOLS


class MyAppPlugin(SparkthPlugin):
    def __init__(self) -> None:
        super().__init__("myapp")
        # Only when MCP clients should see the tools too.
        MCP_TOOLS.add_items(self, MY_APP_TOOLS)
        register_agent(self, MY_APP_AGENT)
```

Register through `register_agent`, not `COMPOSE_AGENTS.add_item`. Constructing the plugin again
is harmless: the loader and a plugin's own tests each build an instance, and equal copies fold into
one. `register_agent` raises, from `sparkth.plugins.compose.lib.exceptions`:

- `InvalidAgentName` for a name that breaks the pattern above;
- `ReservedAgentName` for `compose`, `show_plan`, `drop_plan` or `refuse`;
- `DuplicateAgentName` when another agent, another plugin or a registered MCP tool already holds the name;
- `DuplicateAgentTool` when two of the agent's tools share a name.

The loader logs the failed construction and skips that plugin.

### How Compose uses agents

On every request Compose reads the agents of the plugins enabled for the requesting user, in
plugin-name order. Course design comes from the course design plugin. A plugin switched off
system-wide or by the user contributes no agent and no tools, and neither does a plugin the user
does not hold `plugin.use` at (a `global` grant covers every plugin).

- **Planner.** A planner reads each message and hands it to the one agent whose description fits.
  It runs on the small model of the user's provider, or on the reply's own model when
  `COMPOSE_PLANNER_MODEL` is `same_as_compose`. It answers greetings, questions about what
  Compose can do, and unclear messages (with a question back) itself, and refuses a message no agent covers
  with a fixed sentence in the request's language. A refusal is stored like any other reply, and a
  refused first message still starts a conversation.
- **Agent.** The agent runs on the user's model, with Compose's skeleton wrapped around its
  `prompt`. The skeleton owns the date, the assistant's identity, the output language, and the
  refusal, injection, returning-to-the-planner and offering-choices rules, so a prompt must not repeat them.
  The skeleton also tells every agent how a call that requires approval goes, and the description of
  such a tool says that its calls require approval, so a prompt does not explain approval either.
  A prompt holds
  the agent's workflow, plus any language or guardrail rules specific to it. A prompt that shows a
  block of choices as an example takes the block's tag from `OptionsFence` in
  `sparkth.plugins.compose.lib.enums`, never a hand-written copy. A plugin may import from another
  plugin only through that plugin's `lib` package, as here.
- **Tools.** The agent runs with its own `tools` and no others. A tool call is recorded in
  analytics under the tool's category, or under the agent's name when the tool has none.
- **Callbacks.** A callback is how an agent tells the planner what happened to the work it was given.
  Compose adds two callbacks to every agent without a structured reply, so a plugin doesn't register them or
  mention them in its prompt:
  - `report_step_outcome` is how an agent ends the work it was given, a step of a plan or a request
    outside one. The agent calls `report_step_outcome` with `finished` when the work is delivered, or
    with `failed` when it can't be done. The call goes in the agent's closing reply to the author. An
    agent that is still waiting for the author's answer doesn't call `report_step_outcome`, and the
    work stays in progress, so the author's next message goes straight to the agent.
  - `return_message_to_planner` is for a message that has nothing to do with the agent's work. The
    agent writes nothing to the author, and the planner decides who answers the message instead,
    which can't be that agent again in the same message.

  The author never sees these calls among an agent's tool calls, and they are not audited.

  An agent with a structured reply gets neither callback. Its step finishes when it gives that reply, and has
  failed when it ends without it. A failed step whose agent wrote nothing to the author ends the message with a
  short notice asking the author to try again.
- **Steps.** A step is one piece of work the planner gives to one agent. A step can span across
  multiple messages (also referred to as turns) in the conversation, before it is completed. The
  agent can call however many tools required to complete a step. If the agent requires the author's
  input for completing a step, it asks the author with a message. With the message from the agent,
  the step stays in progress even though the turn has ended. A request
  can need several steps, such as writing a lesson, building an activity for it and publishing both.
  The planner shows the author its plan, a list of its tasks, each one short line, before
  the first step, also when the first step's agent still has to gather the author's requirements,
  such as a course's audience and goals: each agent asks its own questions when its step runs. What
  each step returns goes back to the planner, which runs the next part the author asked for, up to a
  fixed limit of steps a message, without asking between them. A plan may hold
  more steps than a message runs. The plan comes before the first step, and from then on every call
  names the step of the plan it carries out and is rejected if it doesn't fit; each step runs once,
  in order, and none is skipped. An agent carrying out a step is told which step it is and to perform
  only that one, asking the author first what it needs to know as it would on its own, so it leaves
  the plan's other steps to their agents. The planner is asked again only once a step is finished,
  or its agent returned the message to the planner. Until then the step is in progress and stays
  with its agent, which is waiting for the author. The turn stops at the agent's reply, and the
  author's next message carries the step on. When a reply ends with a step in progress, the name of
  that step's agent is saved with the reply, whether or not there is a plan. The author's next message
  then goes straight to that agent, and the planner is asked only after the step ends. If that agent is
  no longer one of the author's agents, the planner is asked first, as usual. Outside a plan a step
  never reports an outcome, so a message runs one step unless its agent returns the message to the
  planner.
  A call an agent makes to a tool that requires approval is not run. The agent's run ends at that call,
  so an agent proposes one change at a time. A step whose agent proposed a call is in progress. A report
  of finished or failed made in the same reply does not count, because the change has not been made yet.
  When another call of the same reply failed, the step has failed and nothing is proposed, because the
  agent's run has ended and it could not tell the author of the failure.
  The turn then ends on a question the code writes after the agent's reply. The question shows the
  proposed call in a fenced block tagged `proposed-call` and the tool's name, with the arguments in full
  as JSON, and offers the choices Confirm and Cancel. The chat shows the block collapsed under the tool's
  name. The proposed call is saved with the reply as `agent_proposed_call`.
  When the author's next message is the Confirm choice, the saved call is approved. It runs with the
  saved arguments, as an ordinary tool call of the agent in progress, before its model is asked. The
  agent then sees the call's result and can propose its next change. Any other message approves
  nothing, and so does Confirm once that agent is no longer one of the author's agents. A step whose
  approved call failed stays in progress.
  The plan isn't part of the reply's text: the author's browser gets it as data, its tasks and the
  step it is at, when the plan is made and as each step starts and runs, and shows it above the
  reply. Each reply that showed the plan keeps it as it stood when the reply ended.
- **Unfinished plans.** A plan a turn leaves unfinished, because an agent asked the author something
  or the turn was stopped or failed, is kept with the reply until its last step has run. A step has
  run once its agent reported it finished: a step in progress, one that failed and one its agent
  returned to the planner have not. A later message carries the plan on from the step it is at: the one after it
  when it has run, and that step itself when it hasn't. When a step's agent returns the message to the
  planner, the plan waits for the rest of that turn. The planner may hand the message to another agent
  outside the plan, and a call that names a step is rejected. A message that doesn't carry the plan on,
  e.g. one about something else or a question about why a step could not be done, leaves it as it was,
  for a later message to carry on. When an agent worked on such a message, the reply ends with a note
  Compose writes, not the planner, that says which step the plan waits at. The note is left out while
  that agent waits for the author. The plan ends only when the author asks to stop it, which the planner
  does with its `drop_plan` tool. No message
  carries the plan on while a step left is for an agent that is no longer enabled. A message that
  reaches its limit as the planner asks for the plan's next step ends with a note Compose writes,
  not the planner: the tasks done, the tasks left, and the choices to continue or to stop here. The
  plan then waits at that step.
- **Replies.** Each agent's reply streams as it is written, and a later step reads what earlier
  steps returned.
  1. **A step whose agent's last tool call failed, whatever the agent reported, or whose agent
     reported it failed.** The step has failed. The turn ends after the agent's reply.
  2. **On failure.** The plan stays at that step as it is not finished, and the next message that
     carries the plan on runs it again.
  3. **After a tool call fails in a step.** The author doesn't see what the agent writes while it
     tries again. The rest of the agent's reply shows one whole message at a time, and that includes
     the closing message in which the agent reports how the step ended.
  4. **An agent's question or choices.** These are what the author reads, and their
     answer continues that work. The step is in progress, so the turn stops there.
  5. **How a turn's replies are stored.** All of a turn's replies are stored as one reply, which
     lists the agents its steps went to. When a step fails, what was written before it is kept as
     a reply marked as interrupted, followed by the error.

## Reacting to a deleted document

A plugin that stores rows referencing a core `Document` has to clear them when the document
goes away. The foreign keys declare `ondelete="CASCADE"`, but `soft_delete_document` is an
`UPDATE`, not a `DELETE`, so that cascade never fires — a row pointing at a soft-deleted
document survives indefinitely unless the plugin removes it.

Register a handler on the `DOCUMENT_DELETED` hook from `sparkth.lib.documents` to be told.
Handlers run inside the deleting transaction, after the document is flagged and before the
flush, so your writes commit or roll back with the deletion. Do not commit in a handler, and
note that raising from one fails the whole delete — which is deliberate, since a half-applied
cleanup is worse than a delete the caller can retry.

```python
# sparkth/plugins/myappplugin/plugin.py
from sparkth.lib.documents import DOCUMENT_DELETED, Document


async def drop_my_rows(session: AsyncSession, document: Document) -> None:
    rows = (await session.exec(select(MyRow).where(MyRow.document_id == document.id))).all()
    for row in rows:
        await session.delete(row)
    await session.flush()


class MyAppPlugin(SparkthPlugin):
    def __init__(self) -> None:
        super().__init__("myapp")
        DOCUMENT_DELETED.add_item(self, drop_my_rows)
```

The document is passed rather than just its id, so a handler needing the owner (to attribute
an analytics event, say) has it without a second query. The compose plugin registers
`detach_deleted_document` this way to take deleted documents out of conversations.

## Complete Example

```python
from fastapi import APIRouter, Depends

from sparkth.lib.mcp.hooks import MCP_TOOLS, Tool
from sparkth.lib.permissions import PLUGIN_USE
from sparkth.lib.permissions.scopes import PLUGIN
from sparkth.lib.routes import register_router
from sparkth.lib.plugins import SparkthPlugin

# Router: every route requires `plugin.use` for this plugin
router = APIRouter(dependencies=[Depends(PLUGIN_USE.require_for_object(PLUGIN, "weather"))])


@router.get("/{city}")
async def get_weather_route(city: str):
    return {"city": city, "temp": 20}


# Plugin (declares its name explicitly)
class WeatherPlugin(SparkthPlugin):
    def __init__(self) -> None:
        super().__init__("weather")
        register_router(self, router)
        MCP_TOOLS.add_item(self, Tool(self.get_weather, category="weather"))

    async def get_weather(self, city: str) -> dict:
        """Get the current weather for a city."""
        return {"city": city, "temperature": 20, "unit": "celsius"}
```

## Testing

```bash
# Start the FastAPI server locally (http://0.0.0.0:7727)
make backend.up.dev

# Test API (routes mount at /api/v1/<plugin-name>)
curl http://localhost:7727/api/v1/myapp/
```

For real-world examples, see the `sparkth/plugins/canvas/` directory.
