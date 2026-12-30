"""Public API for the SQLModel data models that plugins consume.

Plugins import model classes and the shared mixins from here instead of reaching
into ``sparkth.core.models.*`` directly — every internal symbol a plugin imports
becomes an implicit public API and blocks refactoring (see issue #379).

Implementation lives in ``sparkth/core/models/``.
"""

from sparkth.core.analytics.explore.models import AnalyticsView
from sparkth.core.audit.models import AuditEvent
from sparkth.core.models.base import SoftDeleteModel, TimestampedModel, TZDateTime, utc_now
from sparkth.core.models.llm import LLMConfig
from sparkth.core.models.user import User
from sparkth.core.models.user_mapping import LmsUserMapping

__all__ = [
    "AnalyticsView",
    "AuditEvent",
    "User",
    "LLMConfig",
    "LmsUserMapping",
    "TimestampedModel",
    "SoftDeleteModel",
    "TZDateTime",
    "utc_now",
]
