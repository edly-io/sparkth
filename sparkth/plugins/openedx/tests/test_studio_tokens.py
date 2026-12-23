"""Tests for checking an author's JWT against the site that signed it."""

import base64
import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from jwt.algorithms import ECAlgorithm, RSAAlgorithm

from sparkth.plugins.openedx.exceptions import InvalidAuthorToken
from sparkth.plugins.openedx.studio.tokens import get_author_claims
from sparkth.plugins.openedx.tests.studio_helpers import (
    AUDIENCE,
    ISSUER,
    generate_signing_key,
    get_jwks,
    get_site,
    sign_author_token,
)


@pytest.fixture(scope="module")
def signing_key() -> rsa.RSAPrivateKey:
    return generate_signing_key()


def test_a_token_signed_by_the_site_yields_its_claims(signing_key: rsa.RSAPrivateKey) -> None:
    token = sign_author_token(signing_key)

    claims = get_author_claims(token, get_site(signing_key))

    assert claims.lms_user_id == 42
    assert claims.email_verified is True
    remaining = claims.expires_at - datetime.now(timezone.utc)
    assert timedelta(minutes=59) < remaining <= timedelta(hours=1)


def test_a_token_without_a_key_id_is_checked_against_every_site_key(signing_key: rsa.RSAPrivateKey) -> None:
    token = sign_author_token(signing_key, key_id=None)

    assert get_author_claims(token, get_site(signing_key)).lms_user_id == 42


def test_an_unverified_email_is_reported_as_such(signing_key: rsa.RSAPrivateKey) -> None:
    token = sign_author_token(signing_key, email_verified=None)

    assert get_author_claims(token, get_site(signing_key)).email_verified is False


@pytest.mark.parametrize(
    "claim_overrides",
    [
        {"iss": "https://elsewhere.example/oauth2"},
        {"aud": "another-audience"},
        {"exp": None},
        {"user_id": None},
        {"user_id": "42"},
    ],
    ids=["wrong-issuer", "wrong-audience", "no-expiry", "no-user-id", "user-id-not-a-number"],
)
def test_a_token_with_bad_claims_is_rejected(signing_key: rsa.RSAPrivateKey, claim_overrides: dict[str, Any]) -> None:
    token = sign_author_token(signing_key, **claim_overrides)

    with pytest.raises(InvalidAuthorToken):
        get_author_claims(token, get_site(signing_key))


def test_an_expired_token_is_rejected(signing_key: rsa.RSAPrivateKey) -> None:
    token = sign_author_token(signing_key, lifetime=timedelta(seconds=-5))

    with pytest.raises(InvalidAuthorToken):
        get_author_claims(token, get_site(signing_key))


def test_a_token_signed_by_another_key_is_rejected(signing_key: rsa.RSAPrivateKey) -> None:
    token = sign_author_token(generate_signing_key())

    with pytest.raises(InvalidAuthorToken):
        get_author_claims(token, get_site(signing_key))


def test_a_token_naming_an_unknown_key_id_is_rejected(signing_key: rsa.RSAPrivateKey) -> None:
    token = sign_author_token(signing_key, key_id="retired-key")

    with pytest.raises(InvalidAuthorToken):
        get_author_claims(token, get_site(signing_key))


def test_a_token_signed_with_another_algorithm_is_rejected(signing_key: rsa.RSAPrivateKey) -> None:
    token = sign_author_token(signing_key, algorithm="RS256")

    with pytest.raises(InvalidAuthorToken):
        get_author_claims(token, get_site(signing_key))


def test_a_malformed_token_is_rejected(signing_key: rsa.RSAPrivateKey) -> None:
    with pytest.raises(InvalidAuthorToken):
        get_author_claims("not-a-jwt", get_site(signing_key))


def test_a_site_with_no_usable_key_rejects_every_token(signing_key: rsa.RSAPrivateKey) -> None:
    token = sign_author_token(signing_key)

    with pytest.raises(InvalidAuthorToken):
        get_author_claims(token, get_site(signing_key, jwks={"keys": []}))


@pytest.mark.parametrize(
    "jwks",
    [
        {"keys": [{"kty": "oct", "k": "c2VjcmV0LXNlY3JldC1zZWNyZXQtc2VjcmV0", "kid": "test-key"}]},
        {"keys": [{"kty": "EC", "crv": "P-256", "kid": "test-key", "x": "AA", "y": "AA"}]},
        {"keys": "not-a-list"},
    ],
    ids=["symmetric-key", "broken-ec-key", "malformed-set"],
)
def test_a_site_whose_keys_cannot_verify_rs512_rejects_every_token(
    signing_key: rsa.RSAPrivateKey, jwks: dict[str, Any]
) -> None:
    token = sign_author_token(signing_key)

    with pytest.raises(InvalidAuthorToken):
        get_author_claims(token, get_site(signing_key, jwks=jwks))


def test_keys_that_are_not_rsa_public_keys_are_never_tried(signing_key: rsa.RSAPrivateKey) -> None:
    elliptic = json.loads(ECAlgorithm.to_jwk(ec.generate_private_key(ec.SECP256R1()).public_key()))
    private = json.loads(RSAAlgorithm.to_jwk(signing_key))
    token = sign_author_token(signing_key, key_id=None)

    with pytest.raises(InvalidAuthorToken):
        get_author_claims(token, get_site(signing_key, jwks={"keys": [elliptic, private]}))


def test_a_token_signed_with_the_public_key_as_a_shared_secret_is_rejected(signing_key: rsa.RSAPrivateKey) -> None:
    public_pem = signing_key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    header = {"alg": "HS512", "typ": "JWT", "kid": "test-key"}
    claims = {"iss": ISSUER, "aud": AUDIENCE, "exp": 4102444800, "user_id": 42, "email_verified": True}
    signing_input = b".".join(
        base64.urlsafe_b64encode(json.dumps(part).encode()).rstrip(b"=") for part in (header, claims)
    )
    signature = base64.urlsafe_b64encode(hmac.new(public_pem, signing_input, hashlib.sha512).digest()).rstrip(b"=")
    token = (signing_input + b"." + signature).decode()

    with pytest.raises(InvalidAuthorToken):
        get_author_claims(token, get_site(signing_key))


def test_an_unsigned_token_is_rejected(signing_key: rsa.RSAPrivateKey) -> None:
    header = {"alg": "none", "typ": "JWT"}
    claims = {"iss": ISSUER, "aud": AUDIENCE, "exp": 4102444800, "user_id": 42, "email_verified": True}
    token = ".".join(
        base64.urlsafe_b64encode(json.dumps(part).encode()).rstrip(b"=").decode() for part in (header, claims)
    )

    with pytest.raises(InvalidAuthorToken):
        get_author_claims(f"{token}.", get_site(signing_key))


def test_the_rejection_never_repeats_the_token(signing_key: rsa.RSAPrivateKey) -> None:
    token = sign_author_token(signing_key, iss="https://elsewhere.example/oauth2")

    with pytest.raises(InvalidAuthorToken) as raised:
        get_author_claims(token, get_site(signing_key, jwks=get_jwks(signing_key)))

    assert token not in str(raised.value)
