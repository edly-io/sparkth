from functools import lru_cache

from pydantic import Field, HttpUrl
from pydantic_settings import BaseSettings, SettingsConfigDict

from sparkth.lib.plugins import PluginConfig, secret
from sparkth.lib.settings import ENV_FILES


class OpenEdxSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="OPENEDX_",
        env_file=ENV_FILES,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Whether a registered Open edX site may open Compose sessions for its Studio authors.
    studio_sessions_enabled: bool = False


class OpenEdxConfig(PluginConfig):
    lms_url: HttpUrl = Field(..., description="Open edX LMS URL")
    studio_url: HttpUrl = Field(..., description="Open edX Studio URL")
    lms_username: str = Field(..., description="Username for the Open edX instance", min_length=1)
    lms_password: str = Field(
        ...,
        description="Password for the Open edX instance",
        min_length=1,
        json_schema_extra=secret(),
    )


@lru_cache
def get_openedx_settings() -> OpenEdxSettings:
    """Return the Open edX plugin's settings, read once from the environment."""
    return OpenEdxSettings()
