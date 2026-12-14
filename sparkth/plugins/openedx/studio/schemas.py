"""Request and response bodies of the Studio session route.

This module was generated with LLM (Claude) assistance.
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

# A course key in its string form, such as "course-v1:Org+Num+Run".
COURSE_KEY_PATTERN = r"^course-v1:[^/+\s]+\+[^/+\s]+\+[^/+\s]+$"


class StudioSessionRequest(BaseModel):
    """What Studio sends to open a session for the signed-in author.

    Attributes:
        site_id: The id the Open edX site is registered under.
        course_key: The course the author is working in.
        token: The JWT Studio minted for the author.
    """

    model_config = ConfigDict(extra="forbid")

    site_id: str = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=64)
    course_key: str = Field(max_length=255, pattern=COURSE_KEY_PATTERN)
    token: str = Field(min_length=1, max_length=8192, repr=False)


class StudioSessionUser(BaseModel):
    """The Sparkth user a Studio session acts as."""

    id: int
    username: str
    name: str


class StudioSessionResponse(BaseModel):
    """An opened Studio session: the Sparkth token to send with later requests, and who it acts as."""

    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    user: StudioSessionUser
    site_id: str
