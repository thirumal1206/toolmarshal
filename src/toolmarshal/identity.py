"""Agent identity from a verified JWT access token, optionally acting on behalf of a user."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import jwt

# Asymmetric only: HS* would let anyone holding the shared secret mint agents, "none" is no check.
ALGORITHMS = ["RS256", "ES256"]

Authenticate = Callable[[str], "Identity | None"]


@dataclass(frozen=True)
class Identity:
    """Who is calling. ``user`` is set when the agent acts on behalf of someone."""

    agent: str
    user: str | None = None


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def identity_from_claims(claims: dict[str, Any]) -> Identity | None:
    """Map claims to an identity, or None when they name no subject.

    RFC 8693 delegation: ``sub`` is the user and ``act.sub`` the agent. Without ``act``,
    ``sub`` is the agent itself.
    """
    sub = _text(claims.get("sub"))
    if sub is None:
        return None
    act = claims.get("act")
    if act is None:
        return Identity(agent=sub)
    actor = _text(act.get("sub")) if isinstance(act, dict) else None
    return Identity(agent=actor, user=sub) if actor else None


def make_authenticator(key_for: Callable[[str], Any], issuer: str, audience: str) -> Authenticate:
    """Build an authenticator. ``key_for(token)`` returns the verification key for that token.

    Signature, ``exp``, ``iss`` and ``aud`` must all check out; any failure returns None.
    """

    def authenticate(token: str) -> Identity | None:
        try:
            claims = jwt.decode(
                token,
                key_for(token),
                algorithms=ALGORITHMS,
                issuer=issuer,
                audience=audience,
                options={"require": ["exp", "iss", "aud", "sub"]},
            )
        except (jwt.PyJWTError, OSError):
            return None
        return identity_from_claims(claims)

    return authenticate


def jwks_authenticator(jwks_url: str, issuer: str, audience: str) -> Authenticate:
    """Build an authenticator that fetches signing keys from ``jwks_url`` (cached by PyJWT)."""
    client = jwt.PyJWKClient(jwks_url)
    return make_authenticator(lambda t: client.get_signing_key_from_jwt(t).key, issuer, audience)
