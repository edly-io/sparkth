"""User domain exceptions (HTTP-agnostic): user lookups and LMS user mappings."""

from sparkth.core.users.enums import LmsIdentityKind
from sparkth.lib.i18n import _


class UserNotFound(Exception):
    """Raised when a user referenced by id does not exist or has been deleted."""

    def __init__(self, user_id: int) -> None:
        super().__init__(_("User not found: {user_id}").format(user_id=user_id))
        self.user_id = user_id


class LmsUserAlreadyMapped(Exception):
    """Raised when an LMS user already has an active mapping to a Sparkth user."""

    def __init__(self, plugin_name: str, identity_kind: LmsIdentityKind) -> None:
        super().__init__(
            _("This {plugin_name} account is already linked to a Sparkth user.").format(plugin_name=plugin_name)
        )
        self.plugin_name = plugin_name
        self.identity_kind = identity_kind


class UserAlreadyMappedToLms(Exception):
    """Raised when a Sparkth user already has an active mapping of this kind on this LMS."""

    def __init__(self, plugin_name: str, identity_kind: LmsIdentityKind, user_id: int) -> None:
        super().__init__(_("This user is already linked to a {plugin_name} account.").format(plugin_name=plugin_name))
        self.plugin_name = plugin_name
        self.identity_kind = identity_kind
        self.user_id = user_id
