"""AuthZEN 1.0 access evaluation endpoint: a policy decision point over HTTP, backed by OPA."""

import argparse
import json
import os
import string
import sys
import uuid
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from toolmarshal.decision import Request
from toolmarshal.identity import Authenticate, jwks_authenticator
from toolmarshal.opa import check_opa
from toolmarshal.proxy import OPA_ENV, Decide

EVALUATION_PATH = "/access/v1/evaluation"
DISCOVERY_PATH = "/.well-known/authzen-configuration"
MAX_BODY = 64 * 1024
# Rebuilt from these constants so no caller text reaches a header (CodeQL response splitting).
_ID_CHARS = {c: c for c in string.ascii_letters + string.digits + "._-"}
MAX_REQUEST_ID = 128


def _request_id(raw: str) -> str:
    """Return ``raw`` rebuilt from safe characters, or a fresh UUID when it is empty or unsafe."""
    if 0 < len(raw) <= MAX_REQUEST_ID and all(c in _ID_CHARS for c in raw):
        return "".join(_ID_CHARS[c] for c in raw)
    return str(uuid.uuid4())


JWKS_ENV = "TOOLMARSHAL_JWT_JWKS_URL"
ISSUER_ENV = "TOOLMARSHAL_JWT_ISSUER"
AUDIENCE_ENV = "TOOLMARSHAL_JWT_AUDIENCE"
DEFAULT_PORT = 8282  # 8181 is OPA's own default


def _text(obj: object, key: str) -> str | None:
    value = obj.get(key) if isinstance(obj, dict) else None
    return value if isinstance(value, str) and value else None


def parse(body: bytes) -> Request | None:
    """Map an AuthZEN evaluation request to a ``Request``, or None when it is malformed.

    subject.id is the agent, action.name the tool, context.arguments the tool arguments and
    context.tainted whether untrusted content shaped the call.
    """
    try:
        doc: Any = json.loads(body)
    except ValueError:
        return None
    if not isinstance(doc, dict):
        return None
    subject, resource, action = doc.get("subject"), doc.get("resource"), doc.get("action")
    context = doc.get("context", {})
    arguments = context.get("arguments", {}) if isinstance(context, dict) else None
    tainted = context.get("tainted", False) if isinstance(context, dict) else False
    if (
        not isinstance(tainted, bool)
        or not all(_text(o, k) for o, k in ((subject, "type"), (subject, "id"), (resource, "type")))
        or not _text(resource, "id")
        or not (tool := _text(action, "name"))
        or not isinstance(arguments, dict)
    ):
        return None
    return Request(tool, arguments, agent=str(_text(subject, "id")), tainted=tainted)


def make_handler(
    decide: Decide, public_url: str, authenticate: Authenticate | None = None
) -> type[BaseHTTPRequestHandler]:
    """Build the handler. Bodies are generic; the reason for a decision goes to stderr only.

    With ``authenticate`` set, evaluations need a valid Bearer token and the agent and user
    come from the token, never from the request body.
    """
    base = public_url.rstrip("/")

    class Handler(BaseHTTPRequestHandler):
        def _send(
            self, status: int, payload: dict[str, object], extra: dict[str, str] | None = None
        ) -> None:
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            # Echo the caller's id so one call can be traced across both sides.
            self.send_header("X-Request-ID", _request_id(self.headers.get("X-Request-ID") or ""))
            for name, value in (extra or {}).items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            if self.path == DISCOVERY_PATH:
                self._send(
                    200,
                    {
                        "policy_decision_point": base,
                        "access_evaluation_endpoint": base + EVALUATION_PATH,
                    },
                )
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self) -> None:
            if self.path != EVALUATION_PATH:
                self._send(404, {"error": "not found"})
                return
            identity = None
            if authenticate is not None:
                scheme, _, token = (self.headers.get("Authorization") or "").partition(" ")
                identity = authenticate(token) if scheme.lower() == "bearer" and token else None
                if identity is None:
                    self._send(401, {"error": "unauthorized"}, {"WWW-Authenticate": "Bearer"})
                    return
            raw_size = self.headers.get("Content-Length") or "0"
            if not raw_size.isascii() or not raw_size.isdigit() or int(raw_size) > MAX_BODY:
                self._send(400, {"error": "bad request"})
                return
            size = int(raw_size)
            request = parse(self.rfile.read(size))
            if request is None:
                self._send(400, {"error": "bad request"})
                return
            if identity is not None:
                request = replace(request, agent=identity.agent, user=identity.user)
            decision = decide(request)
            self.log_message("%s", decision.reason)
            self._send(200, {"decision": decision.allow})

    return Handler


def main(argv: list[str] | None = None) -> int:
    """Serve the AuthZEN endpoint on localhost, deciding through the OPA at TOOLMARSHAL_OPA_URL."""
    parser = argparse.ArgumentParser(prog="toolmarshal-authzen")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args(argv)
    url = os.environ.get(OPA_ENV)
    if not url:
        print(f"{OPA_ENV} is required", file=sys.stderr)
        return 2
    jwt_env = [os.environ.get(n) for n in (JWKS_ENV, ISSUER_ENV, AUDIENCE_ENV)]
    if any(jwt_env) and not all(jwt_env):
        print(f"{JWKS_ENV}, {ISSUER_ENV} and {AUDIENCE_ENV} must be set together", file=sys.stderr)
        return 2
    authenticate = jwks_authenticator(*jwt_env) if all(jwt_env) else None  # type: ignore[arg-type]
    server = ThreadingHTTPServer(
        ("127.0.0.1", args.port),
        make_handler(lambda r: check_opa(r, url), f"http://127.0.0.1:{args.port}", authenticate),
    )
    print(f"toolmarshal-authzen listening on 127.0.0.1:{server.server_port}", file=sys.stderr)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
