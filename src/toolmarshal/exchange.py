"""RFC 8693 token exchange: the client's token is swapped before anything goes upstream."""

import base64
import ipaddress
import json
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from http.client import HTTPException
from typing import IO
from urllib.error import HTTPError
from urllib.parse import quote_plus, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, build_opener
from urllib.request import Request as HttpRequest

GRANT = "urn:ietf:params:oauth:grant-type:token-exchange"
ACCESS_TOKEN = "urn:ietf:params:oauth:token-type:access_token"  # noqa: S105 - a type URI
ENV = tuple(f"TOOLMARSHAL_EXCHANGE_{n}" for n in ("URL", "CLIENT_ID", "CLIENT_SECRET", "AUDIENCE"))
CONNECT_SCOPE = "mcp:connect"
# RFC 6749 scope-token: no space, so one tool name can never ask for two scopes.
_SCOPE_TOKEN = re.compile(r"[\x21\x23-\x5b\x5d-\x7e]+")
_TOKEN = re.compile(r"[\x21-\x7e]+")
# invalid_request is what RFC 8693 returns for a bad subject token
_STATUS = {
    "invalid_request": 401,
    "invalid_grant": 401,
    "invalid_scope": 403,
    "invalid_target": 403,
}


class ExchangeError(Exception):
    """No token was issued. ``status`` is the HTTP status for the client."""

    def __init__(self, status: int, reason: str) -> None:
        """Keep the status next to a reason that holds no token or secret."""
        super().__init__(reason)
        self.status = status


Exchange = Callable[[str, str | None], str]


def swap_authorization(exchange: Exchange, authorization: str, tool: str | None) -> str:
    """Turn the client's ``Authorization`` value into the one to send upstream."""
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise ExchangeError(401, "no bearer token")
    return f"Bearer {exchange(token.strip(), tool)}"


def scope_for(tool: str | None) -> str:
    """Return the scope to ask for. The prefix keeps a tool name from matching an IdP scope."""
    if tool is None:
        return CONNECT_SCOPE
    if not _SCOPE_TOKEN.fullmatch(tool):
        raise ExchangeError(403, "tool name cannot be used as a scope")
    return f"tool:{tool}"


class _NoRedirect(HTTPRedirectHandler):
    # urllib would resend the client secret to wherever the redirect points
    def redirect_request(
        self, req: HttpRequest, fp: IO[bytes], code: int, msg: str, headers: object, newurl: str
    ) -> None:
        return None


def _is_loopback(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


def _refusal(exc: HTTPError) -> ExchangeError:
    try:
        code = str(json.load(exc).get("error"))
    except (OSError, ValueError, AttributeError):
        code = "unreadable"
    # only known codes are echoed: the body is the server's text
    known = code if code in _STATUS else "other"
    return ExchangeError(_STATUS.get(code, 502), f"token endpoint {exc.code}: {known}")


@dataclass(frozen=True)
class TokenExchange:
    """Client of one token endpoint, for one downstream audience."""

    url: str
    client_id: str
    client_secret: str = field(repr=False)
    audience: str
    timeout: float = 5.0

    def __post_init__(self) -> None:
        """Refuse to send the secret and user tokens in clear text off this machine."""
        parts = urlsplit(self.url)
        if parts.scheme != "https" and not (
            parts.scheme == "http" and _is_loopback(parts.hostname or "")
        ):
            msg = "token endpoint must be https, or http on loopback"
            raise ValueError(msg)

    def __call__(self, subject_token: str, tool: str | None) -> str:
        """Swap ``subject_token`` for a token scoped to ``tool``, or raise ``ExchangeError``."""
        form = urlencode(
            {
                "grant_type": GRANT,
                "subject_token": subject_token,
                "subject_token_type": ACCESS_TOKEN,
                "requested_token_type": ACCESS_TOKEN,
                "audience": self.audience,
                "scope": scope_for(tool),
            }
        )
        pair = f"{quote_plus(self.client_id)}:{quote_plus(self.client_secret)}"
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": "Basic " + base64.b64encode(pair.encode()).decode(),
        }
        http = HttpRequest(self.url, form.encode(), headers, method="POST")  # noqa: S310
        try:
            with build_opener(_NoRedirect).open(http, timeout=self.timeout) as resp:
                body = json.load(resp)
            token, kind = body["access_token"], body["token_type"]
        except HTTPError as exc:
            raise _refusal(exc) from None
        except (OSError, HTTPException, ValueError, KeyError, TypeError) as exc:
            raise ExchangeError(502, f"token endpoint failed: {type(exc).__name__}") from None
        if not (isinstance(token, str) and _TOKEN.fullmatch(token)):
            raise ExchangeError(502, "token endpoint sent no usable token")
        if str(kind).lower() != "bearer":
            raise ExchangeError(502, "token endpoint sent a non bearer token")
        return token


def exchange_from_env() -> TokenExchange | None:
    """Build the exchanger from the environment: all four variables or none."""
    values = [os.environ.get(name, "") for name in ENV]
    if not any(values):
        return None
    if not all(values):
        msg = f"set all of {', '.join(ENV)} or none"
        raise ValueError(msg)
    url, client_id, secret, audience = values
    return TokenExchange(url, client_id, secret, audience)
