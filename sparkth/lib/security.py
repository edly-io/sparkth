"""Public API for issuing Sparkth access tokens.

``create_access_token`` signs the bearer token a signed-in user sends with every request.
"""

from sparkth.core.security import create_access_token

__all__ = ["create_access_token"]
