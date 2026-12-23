"""Checks the JWT Studio mints for an author against the site that signed it.

This module was generated with LLM (Claude) assistance.
"""

from dataclasses import dataclass
from datetime import datetime, timezone

import jwt
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey

from sparkth.lib.i18n import _
from sparkth.lib.log import get_logger
from sparkth.plugins.openedx.constants import AUTHOR_TOKEN_ALGORITHM
from sparkth.plugins.openedx.exceptions import InvalidAuthorToken
from sparkth.plugins.openedx.models import OpenEdxSite

logger = get_logger(__name__)


@dataclass(frozen=True)
class AuthorClaims:
    """What a verified author token says about its bearer.

    Attributes:
        lms_user_id: The author's user id on the Open edX site.
        email_verified: Whether the site has verified the author's email.
        expires_at: When the token stops being valid.
    """

    lms_user_id: int
    email_verified: bool
    expires_at: datetime


def _get_candidate_keys(token: str, site: OpenEdxSite) -> list[RSAPublicKey]:
    """Return the site's RSA public keys that may have signed ``token``: the one its header names, or all.

    A key of any other kind can verify no author token, so it is left out.

    Raises:
        jwt.InvalidTokenError: the token cannot be read.
        jwt.PyJWKSetError: the site holds no usable key.
    """
    key_set = jwt.PyJWKSet.from_dict(site.jwks)
    key_id = jwt.get_unverified_header(token).get("kid")
    return [
        key.key
        for key in key_set.keys
        if isinstance(key.key, RSAPublicKey) and (key_id is None or key.key_id == key_id)
    ]


def _get_verified_payload(token: str, site: OpenEdxSite) -> dict[str, object]:
    """Return the payload of ``token`` once one of the site's keys verifies it.

    Raises:
        jwt.InvalidTokenError: no key verifies the token, or its issuer, audience or expiry is wrong.
        jwt.PyJWKSetError: the site holds no usable key.
    """
    failure: jwt.InvalidTokenError = jwt.InvalidSignatureError("No site key matches the token")
    for key in _get_candidate_keys(token, site):
        try:
            payload: dict[str, object] = jwt.decode(
                token,
                key,
                algorithms=[AUTHOR_TOKEN_ALGORITHM],
                issuer=site.jwt_issuer,
                audience=site.jwt_audience,
                options={"require": ["exp", "iss", "aud"]},
            )
        except jwt.InvalidSignatureError as e:
            failure = e
            continue
        return payload
    raise failure


def get_author_claims(token: str, site: OpenEdxSite) -> AuthorClaims:
    """Return the claims of an author token after verifying that ``site`` signed it.

    The token must be signed with RS512 by one of the site's public keys, carry the site's issuer
    and audience, be unexpired and name the author's numeric user id. The reason a token fails is
    logged by type only, and the token itself is never logged or repeated in the error.

    Raises:
        InvalidAuthorToken: the token fails any of those checks.
    """
    try:
        payload = _get_verified_payload(token, site)
    except (jwt.InvalidTokenError, jwt.InvalidKeyError, jwt.PyJWKSetError) as e:
        logger.warning(f"Rejected an author token for Open edX site '{site.id}': {type(e).__name__}")
        raise InvalidAuthorToken(_("The Studio token is not valid for this site")) from None

    lms_user_id = payload.get("user_id")
    expires_at = payload.get("exp")
    # bool is an int subclass, so it is ruled out by name.
    if not isinstance(lms_user_id, int) or isinstance(lms_user_id, bool) or not isinstance(expires_at, (int, float)):
        logger.warning(f"Rejected an author token for Open edX site '{site.id}': no numeric user id")
        raise InvalidAuthorToken(_("The Studio token is not valid for this site"))

    return AuthorClaims(
        lms_user_id,
        payload.get("email_verified") is True,
        datetime.fromtimestamp(expires_at, timezone.utc),
    )
