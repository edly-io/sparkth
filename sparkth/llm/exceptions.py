from sparkth.lib.i18n import _


class LLMConfigNotFoundError(ValueError):
    """Raised when an LLM config is not found."""

    def __init__(self, config_id: int, user_id: int) -> None:
        super().__init__(
            _("LLMConfig {config_id} not found for user {user_id}").format(config_id=config_id, user_id=user_id)
        )


class LLMConfigModelNotSetError(ValueError):
    """Raised when the model field is empty on an LLM config."""


class LLMConfigValidationError(ValueError):
    """Raised when a field value is invalid (e.g. model not allowed for provider)."""


class LLMConfigInactiveError(ValueError):
    """Raised when an LLM config exists but is inactive."""

    def __init__(self) -> None:
        super().__init__(
            _(
                "The selected AI configuration is deactivated. "
                "Go to AI Keys to reactivate it, or choose a different configuration in the chat settings."
            )
        )


class LLMConfigDuplicateNameError(ValueError):
    """Raised when an LLM config with the same name already exists for the user."""

    def __init__(self, name: str) -> None:
        super().__init__(_("An LLM config with name '{name}' already exists for this user.").format(name=name))


class LLMServiceConfigUnavailableError(ValueError):
    """Raised when a key a service account holds for other users cannot be used.

    One error for a key that is missing, deleted, deactivated or without a model: the person
    using it owns none of those and can fix none of them. The message names no account.
    """

    def __init__(self) -> None:
        super().__init__("The shared AI key is not available.")
