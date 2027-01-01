from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from redis.asyncio import ConnectionPool

# Env files every BaseSettings class in the app and plugins must read, in order:
# `.env` holds dev defaults; `.env.local` (git-ignored) holds sensitive creds and
# local overrides and takes precedence. Real environment variables (CI, prod/k8s)
# still win over both. Plugins import this via sparkth.lib.settings.
ENV_FILES = (".env", ".env.local")


class LanguageInfo(NamedTuple):
    """Display names for a supported language.

    Attributes:
        name: The language's name in English, for logs and admin surfaces.
        native_name: The endonym, for the user-facing picker — someone looking
            for their language reads it in their own language.
    """

    name: str
    native_name: str


# The languages the platform ships an interface in: the set a user may store as their
# preference, and the set DEFAULT_LANGUAGE is validated against. It does not constrain
# AI-generated output — the model writes in the language of the conversation, whatever
# that is — so membership here is about shipped translations, not model quality.
#
# Keys are BCP 47 tags (RFC 5646) — the hyphenated form HTML `lang`,
# `Accept-Language` and the JS `Intl` API all consume; never the underscored POSIX
# form.
#
# The list is deliberately short. A language is added only once a full interface
# translation for it exists and has been reviewed. It sits beside Settings because the
# startup validation below is its first consumer.
SUPPORTED_LANGUAGES: dict[str, LanguageInfo] = {
    "en": LanguageInfo("English", "English"),
    "es": LanguageInfo("Spanish", "Español"),
    "fr": LanguageInfo("French", "Français"),
}


def is_supported_language(tag: str) -> bool:
    """Whether ``tag`` is one of the platform's supported BCP 47 tags.

    The single expression of allowlist membership: ``DEFAULT_LANGUAGE`` validation
    and every other caller share it, so the rule cannot drift between what the
    platform accepts as its default and what it accepts from a user. Matching is
    exact and case-sensitive — ``en-US`` and ``EN`` are unsupported rather than
    normalised to ``en``.
    """
    return tag in SUPPORTED_LANGUAGES


class Settings(BaseSettings):
    # hide_input_in_errors keeps passwords and keys out of the startup log when a value is rejected.
    model_config = SettingsConfigDict(
        env_file=ENV_FILES, env_file_encoding="utf-8", extra="ignore", hide_input_in_errors=True
    )
    DATABASE_URL: str
    ANALYTICS_DATABASE_URL: str
    SECRET_KEY: str
    ALGORITHM: str = "HS512"
    # 60 minutes * 24 hours * 8 days = 11520 minutes
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 8
    FRONTEND_DIR: Path = Path("frontend/out")
    # Serve the static frontend export from FRONTEND_DIR at "/". Off by default so
    # native/dev runs never serve a stale export; the production image enables it.
    SERVE_FRONTEND: bool = False
    REGISTRATION_ENABLED: bool = False
    # Number of trusted reverse-proxy hops in front of the app. 0 (default)
    # means X-Forwarded-For is ignored entirely (the header is client-forgeable)
    # and the socket peer address is used, e.g. for the audit trail's request_ip.
    TRUSTED_PROXY_HOPS: int = 0
    # Audit retention (NIST AU-11): how many days audit events are kept before the
    # `audit purge` CLI command deletes them, by default and per event category
    # (the part of the event type before the dot, e.g. {"tool": 365}). 0 keeps a
    # category forever. Retention is the only sanctioned deletion of audit rows.
    AUDIT_RETENTION_DAYS: int = 3 * 365
    AUDIT_RETENTION_OVERRIDES: dict[str, int] = {}
    # The platform-wide language preference: what applies to a user who has not
    # picked one, and the value reported as the default to clients.
    # Must be a key of SUPPORTED_LANGUAGES; validated below so an unsupported value
    # fails fast at startup rather than being accepted and served as the default.
    DEFAULT_LANGUAGE: str = "en"

    # Google OAuth
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_AUTH_REDIRECT_URI: str = "http://localhost:7727/api/v1/auth/google/callback"

    # Email / SMTP
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_USE_TLS: bool = True
    SMTP_FROM_EMAIL: str = ""
    SMTP_FROM_NAME: str = "Sparkth"

    # Email verification (uses the shared REDIS_URL below for resend rate limiting)
    EMAIL_VERIFICATION_TOKEN_TTL_HOURS: int = 24
    EMAIL_VERIFICATION_RESEND_COOLDOWN_SECONDS: int = 60
    FRONTEND_BASE_URL: str = "http://localhost:7727"

    # Self-service password reset (shares REDIS_URL for request rate limiting)
    PASSWORD_RESET_TOKEN_TTL_MINUTES: int = 60
    PASSWORD_RESET_COOLDOWN_SECONDS: int = 60

    MEMORY_PROFILING_ENABLED: bool = False

    # The tiktoken encoding used to estimate how many tokens a text takes.
    LLM_TOKEN_ENCODING: str = "cl100k_base"

    # Encrypts stored AI keys and each user's plugin config.
    ENCRYPTION_KEY: str
    REDIS_URL: str = "redis://localhost:6379/0"
    REDIS_KEY_TTL: int = 3600

    # How long a user's permission grants stay in the shared permission cache. A direct database edit of the permission
    # grants goes unseen until `make cli -- roles clear-permission-cache` runs or the entry expires. 0 stops
    # reading and storing entries, but a permission grant write still replaces the permission cache token.
    PERMISSION_CACHE_TTL_SECONDS: int = 60

    @field_validator("DEFAULT_LANGUAGE")
    @classmethod
    def _check_supported(cls, v: str) -> str:
        if not is_supported_language(v):
            supported = ", ".join(sorted(SUPPORTED_LANGUAGES))
            raise ValueError(f"DEFAULT_LANGUAGE must be one of: {supported}")
        return v

    @field_validator("REDIS_URL")
    @classmethod
    def _check_redis_url(cls, redis_url: str) -> str:
        """Reject a Redis URL that no Redis client can be opened from.

        Args:
            redis_url: The configured Redis URL.

        Returns:
            The URL, unchanged.

        Raises:
            ValueError: The URL has no ``redis://``, ``rediss://`` or ``unix://`` scheme, its port is not a
                number, or one of its connection options has an invalid value.
        """
        try:
            ConnectionPool.from_url(redis_url)
        except ValueError:
            # The parser's message can quote part of the password.
            raise ValueError(
                "REDIS_URL is not a valid Redis URL. Check its scheme, port and options, and percent-encode "
                "special characters in the password."
            ) from None
        return redis_url


@lru_cache
def get_settings() -> Settings:
    return Settings()


# Path the FastMCP app is mounted on (sparkth/main.py). The audit context
# middleware stamps AuditSource.MCP on every request under this mount.
MCP_MOUNT_PATH = "/ai"


# Plugin Configuration
# List of plugin module paths to load (all enabled by default)
# Format: "module.path:ClassName"
PLUGINS = [
    "sparkth.plugins.canvas.plugin:CanvasPlugin",
    "sparkth.plugins.openedx.plugin:OpenEdxPlugin",
    "sparkth.plugins.compose.plugin:ComposePlugin",
    "sparkth.plugins.course_design.plugin:CourseDesignPlugin",
    "sparkth.plugins.googledrive.plugin:GoogleDrivePlugin",
    "sparkth.plugins.slack.plugin:Slack",
    "sparkth.plugins.moodle.plugin:MoodlePlugin",
    "sparkth.plugins.pxc.plugin:PxcPlugin",
    "sparkth.plugins.rag.plugin:RagPlugin",
    "sparkth.plugins.storyboard.plugin:StoryboardPlugin",
]


def get_plugin_settings() -> list[str]:
    """
    Get list of plugin module paths to load.
    All plugins returned are enabled by default.

    Returns:
        List of plugin module strings in format "module.path:ClassName"
    """
    return PLUGINS
