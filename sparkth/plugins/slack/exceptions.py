from sparkth.plugins.slack.constants import WORKSPACE_ALREADY_CONNECTED_MESSAGE


class SlackSignatureError(Exception):
    """Raised when a Slack request signature cannot be verified."""


class WorkspaceAlreadyConnectedError(Exception):
    """Raised when connecting a Slack workspace while one is already connected."""

    def __init__(self) -> None:
        super().__init__(str(WORKSPACE_ALREADY_CONNECTED_MESSAGE))
