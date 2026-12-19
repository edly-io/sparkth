"""Public API for creating user accounts from a plugin.

``create_passwordless_user`` creates the account of a user an identity provider has already
authenticated: no password, a verified email and the default roles.
"""

from sparkth.services.users.registration import create_passwordless_user

__all__ = ["create_passwordless_user"]
