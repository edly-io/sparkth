"""Base class of every analytics event.

A subclass declares its ``event_type``, its ``version`` and one field for each value it stores. The type of a plugin's
event starts with the name of the plugin. For example, a plugin named ``foo`` declares ``foo.created``.
"""

from datetime import datetime
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict, Field

from sparkth.core.models.base import utc_now


class AnalyticsEventSchema(BaseModel):
    """Describe one version of an analytics event.

    A field that the event does not declare is rejected.

    Attributes:
        event_type: The name of the event.
        version: The version of the event's fields.
        actor_id: The id of the acting user.
        occurred_at: The moment the event is created. It can not be passed.
    """

    model_config = ConfigDict(extra="forbid")

    event_type: ClassVar[str]
    version: ClassVar[int]

    actor_id: str
    # __init__ always sets the time. Without a default, mypy would ask every caller for it.
    occurred_at: datetime = Field(default_factory=utc_now)

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        missing = [attr for attr in ("event_type", "version") if not hasattr(cls, attr)]
        if missing:
            raise TypeError(f"{cls.__qualname__} must declare {missing} as class attributes")

    def __init__(self, **kwargs: Any) -> None:
        """Create the event at the current time.

        Args:
            **kwargs: The actor and the fields of the event.

        Raises:
            TypeError: A time is passed.
            ValidationError: A field is missing, wrong or unknown.
        """
        super().__init__(**kwargs, occurred_at=utc_now())

    def to_dict(self) -> dict[str, Any]:
        """Turn the event into a dict, with the columns of the events table as keys.

        Returns:
            The time, type, version, actor and payload of the event.
        """
        return {
            "occurred_at": self.occurred_at,
            "event_type": self.event_type,
            "event_version": self.version,
            "actor_id": self.actor_id,
            "payload": self.model_dump(mode="json", exclude={"actor_id", "occurred_at"}),
        }
