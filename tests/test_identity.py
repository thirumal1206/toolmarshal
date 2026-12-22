import time
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from toolmarshal.identity import Identity, identity_from_claims, make_authenticator

ISS, AUD = "https://idp.test", "toolmarshal"
KEY = ec.generate_private_key(ec.SECP256R1())
OTHER = ec.generate_private_key(ec.SECP256R1())


def _token(key: Any = KEY, alg: str = "ES256", **claims: Any) -> str:
    base = {"iss": ISS, "aud": AUD, "sub": "agent-1", "exp": int(time.time()) + 60}
    body = {k: v for k, v in {**base, **claims}.items() if v is not None}
    return jwt.encode(body, key, algorithm=alg)


authenticate = make_authenticator(lambda _t: KEY.public_key(), ISS, AUD)


def test_agent_token_is_the_agent() -> None:
    assert authenticate(_token()) == Identity("agent-1")


def test_act_claim_makes_sub_the_user() -> None:
    token = _token(sub="alice", act={"sub": "support-bot"})
    assert authenticate(token) == Identity("support-bot", user="alice")


@pytest.mark.parametrize(
    "claims",
    [
        {"exp": int(time.time()) - 10},
        {"exp": None},
        {"iss": "https://evil.test"},
        {"iss": None},
        {"aud": "other"},
        {"aud": None},
        {"sub": None},
    ],
    ids=["expired", "no-exp", "wrong-iss", "no-iss", "wrong-aud", "no-aud", "no-sub"],
)
def test_bad_claims_are_rejected(claims: dict[str, Any]) -> None:
    assert authenticate(_token(**claims)) is None


def test_wrong_signature_is_rejected() -> None:
    assert authenticate(_token(key=OTHER)) is None


def test_hmac_token_is_rejected() -> None:
    assert authenticate(_token(key="x" * 32, alg="HS256")) is None


def test_garbage_is_rejected() -> None:
    assert authenticate("not.a.jwt") is None


def test_key_lookup_failure_is_rejected() -> None:
    def down(_token: str) -> Any:
        raise OSError

    assert make_authenticator(down, ISS, AUD)(_token()) is None


@pytest.mark.parametrize(
    "claims",
    [{}, {"sub": ""}, {"sub": "u", "act": {}}, {"sub": "u", "act": "bot"}],
    ids=["no-sub", "empty-sub", "act-without-sub", "act-not-object"],
)
def test_claims_without_a_usable_identity(claims: dict[str, Any]) -> None:
    assert identity_from_claims(claims) is None
