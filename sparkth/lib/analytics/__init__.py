"""Public API for the analytics emission gateway.

All application code and plugins import analytics functionality from here rather
than reaching into ``sparkth.core.analytics.*`` directly. Implementation lives in
``sparkth/core/analytics/``.

Plugins:
  - subclass ``AnalyticsEventSchema`` to define an event payload schema (declaring
    ``event_type``/``version``),
  - register it from their ``__init__`` via ``register_event_schema(self, MyEvent)``,
  - create an event with its ``actor_id``, ``add()`` it to an ``AnalyticsEventBuffer`` and write the
    buffer's events with ``flush()``,
  - list the registered event types and their payload fields with ``event_catalog``,
  - measure one event type's raw events, filtered and grouped by payload fields, with
    ``measure_raw_events`` (an ``ExploreQuery``; bad names or values raise ``ExploreQueryError``),
  - save a user's Explore configs as private views with ``create_view``, ``list_views``,
    ``get_view``, ``update_view`` and ``delete_view``,
  - read a continuous aggregate by range and bucket with ``read_rollup`` (payload-key
    dims, no SQL), taking the range as ``RangeQuery``,
  - add a headline figure to the Overview with ``register_summary_figure`` (a
    ``SummaryFigure`` whose count usually sums ``read_rollup`` rows).
"""

import inspect
from dataclasses import replace
from types import ModuleType

from sparkth.core.analytics import ANALYTICS_EVENTS, get_event_schema
from sparkth.core.analytics.buffer import AnalyticsEventBuffer
from sparkth.core.analytics.catalog import EventCatalogEntry, EventField, FilterFieldType, catalog_entry, event_catalog
from sparkth.core.analytics.exceptions import (
    AnalyticsViewAlreadyExists,
    AnalyticsViewNotFound,
    ContinuousAggregateNotFound,
    DuplicateEventTypeError,
    EventNamespaceError,
    ExploreQueryError,
    InvalidFilterValue,
    UngroupableExploreField,
    UnknownEventTypeError,
    UnknownExploreEvent,
    UnknownExploreField,
)
from sparkth.core.analytics.explore import (
    GROUP_LIMIT,
    ChartKind,
    ExplorePoint,
    ExploreQuery,
    ExploreResult,
    ExploreTotal,
    Measure,
    ViewConfig,
    ViewFilter,
    create_view,
    delete_view,
    get_view,
    list_views,
    measure_raw_events,
    update_view,
)
from sparkth.core.analytics.gateway import ingest_event
from sparkth.core.analytics.hooks import SUMMARY_FIGURES
from sparkth.core.analytics.maintenance import backfill_continuous_aggregates
from sparkth.core.analytics.reads import (
    Bucket,
    LoginsPoint,
    RangeQuery,
    SummaryCount,
    get_logins,
    read_rollup,
    summarize,
)
from sparkth.core.analytics.schemas.base import AnalyticsEventSchema
from sparkth.core.analytics.schemas.v1 import LoginMethod, UserEmailVerified, UserLoggedIn, UserRegistered
from sparkth.core.analytics.types import Count, SummaryFigure
from sparkth.lib.log import get_logger
from sparkth.lib.plugins import SparkthPlugin

logger = get_logger(__name__)

__all__ = [
    "AnalyticsViewAlreadyExists",
    "AnalyticsViewNotFound",
    "create_view",
    "delete_view",
    "get_view",
    "list_views",
    "update_view",
    "ChartKind",
    "ViewConfig",
    "ViewFilter",
    "AnalyticsEventBuffer",
    "AnalyticsEventSchema",
    "LoginMethod",
    "UserEmailVerified",
    "UserLoggedIn",
    "UserRegistered",
    "Bucket",
    "Count",
    "SUMMARY_FIGURES",
    "SummaryCount",
    "SummaryFigure",
    "summarize",
    "register_summary_figure",
    "RangeQuery",
    "read_rollup",
    "ContinuousAggregateNotFound",
    "DuplicateEventTypeError",
    "EventCatalogEntry",
    "EventField",
    "FilterFieldType",
    "EventNamespaceError",
    "ExplorePoint",
    "ExploreQuery",
    "ExploreQueryError",
    "ExploreResult",
    "ExploreTotal",
    "GROUP_LIMIT",
    "InvalidFilterValue",
    "UngroupableExploreField",
    "Measure",
    "UnknownExploreEvent",
    "UnknownExploreField",
    "measure_raw_events",
    "UnknownEventTypeError",
    "backfill_continuous_aggregates",
    "catalog_entry",
    "event_catalog",
    "get_event_schema",
    "LoginsPoint",
    "get_logins",
    "ingest_event",
    "register_event_schema",
    "register_event_schemas",
]


def register_event_schema(plugin: SparkthPlugin, schema: type[AnalyticsEventSchema]) -> None:
    """Register a plugin's event schema on the ``ANALYTICS_EVENTS`` hook.

    Call this from a plugin's ``__init__``. Registration happens at
    import time, straight into the ``ANALYTICS_EVENTS`` hook the gateway resolves
    against.

    Two startup-fatal guards, enforced here so a misconfigured plugin crashes the
    process at import rather than when the first event is created (a third — that the schema declares
    ``event_type``/``version`` — is enforced on ``AnalyticsEventSchema`` itself, at
    class-definition time, via ``__init_subclass__``):

    - **Namespace.** ``event_type`` must be prefixed with the contributing plugin's
      name (e.g. plugin ``slack`` → ``"slack.*"``), else ``EventNamespaceError``.
      This stops a plugin squatting a core or another plugin's event name.
    - **Collision.** A *different* class claiming an already-registered
      ``(event_type, version)`` raises ``DuplicateEventTypeError``. Re-registering the
      identical class is a no-op, so constructing a plugin more than once — a module
      re-import, or a test building its own instance — is not a collision. Only a
      different class can squat a name, which is what the guard is for.
    """
    if not schema.event_type.startswith(f"{plugin.name}."):
        logger.error(
            "Plugin '%s' analytics event '%s' is not namespaced under the plugin name",
            plugin.name,
            schema.event_type,
        )
        raise EventNamespaceError(plugin.name, schema.event_type)

    try:
        ANALYTICS_EVENTS.add_item(schema)
    except ValueError as err:
        logger.error(
            "Plugin '%s' analytics event '%s' v%s collides with an already-registered schema",
            plugin.name,
            schema.event_type,
            schema.version,
        )
        raise DuplicateEventTypeError(schema.event_type, schema.version) from err
    logger.info(
        "Registered analytics event '%s' v%s from plugin '%s'",
        schema.event_type,
        schema.version,
        plugin.name,
    )


def register_event_schemas(plugin: SparkthPlugin, module: ModuleType) -> None:
    """Register every event schema ``module`` defines, in one call.

    Each schema goes through :func:`register_event_schema`, so the namespace and
    collision guards apply unchanged.
    """
    for _name, schema in inspect.getmembers(module, inspect.isclass):
        if issubclass(schema, AnalyticsEventSchema) and schema.__module__ == module.__name__:
            register_event_schema(plugin, schema)


def register_summary_figure(plugin: SparkthPlugin, figure: SummaryFigure) -> None:
    """Add a plugin's figure to the analytics Overview, tagged with the plugin's name.

    Call from the plugin's ``__init__`` with a figure built once at module level. Registering an
    equal figure again is a no-op; a different figure under a taken key raises ``ValueError``.
    """
    figure = replace(figure, plugin=plugin.name)
    if SUMMARY_FIGURES.get(figure.key) != figure:
        SUMMARY_FIGURES.add_item(figure)
