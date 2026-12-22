"""Analytics events for the compose plugin — instructor course-authoring activity.

Schemas live in :mod:`~sparkth.plugins.compose.analytics.events`, the emission helpers and
scheduling surfaces in :mod:`~sparkth.plugins.compose.analytics.utils`. Both are re-exported
here, which is what every call site imports from.
The records the events are emitted from live in :mod:`~sparkth.plugins.compose.analytics.types` and are
imported from there.
"""

from sparkth.plugins.compose.analytics.events import (
    ComposeAttachmentUnusable,
    ComposeConversationStarted,
    ComposeDocumentAttached,
    ComposeDocumentDetached,
    ComposeDocumentsSkipped,
    ComposeMessageSent,
    ComposeRagSearchClassified,
    ComposeRagSearchCompleted,
    ComposeScopeClassified,
    ComposeToolInvoked,
    ComposeTurnFailed,
    ComposeTurnServed,
    ComposeTurnServedV2,
    ComposeTurnServedV3,
    ScopeVerdict,
    SearchResult,
    StopPoint,
    ToolOutcome,
    TurnFailureCause,
)
from sparkth.plugins.compose.analytics.utils import (
    ComposeAttachmentAnalytics,
    ComposeTurnAnalytics,
    as_utc,
    emit_documents_detached,
    emit_rag_search_completed,
    emit_turn_served,
    executed_tools_from,
    rag_search_event,
    record_turn_failed,
)

__all__ = [
    "ComposeAttachmentAnalytics",
    "ComposeAttachmentUnusable",
    "ComposeConversationStarted",
    "ComposeDocumentAttached",
    "ComposeDocumentDetached",
    "ComposeDocumentsSkipped",
    "ComposeMessageSent",
    "ComposeRagSearchClassified",
    "ComposeRagSearchCompleted",
    "ComposeScopeClassified",
    "ComposeToolInvoked",
    "ComposeTurnAnalytics",
    "ComposeTurnFailed",
    "ComposeTurnServed",
    "ComposeTurnServedV2",
    "ComposeTurnServedV3",
    "ScopeVerdict",
    "SearchResult",
    "StopPoint",
    "ToolOutcome",
    "TurnFailureCause",
    "as_utc",
    "emit_turn_served",
    "emit_documents_detached",
    "emit_rag_search_completed",
    "executed_tools_from",
    "rag_search_event",
    "record_turn_failed",
]
