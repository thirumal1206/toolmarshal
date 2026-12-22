import base64
import json
import threading
from collections.abc import Iterator
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, ClassVar
from urllib.parse import parse_qs

import pytest

from toolmarshal.decision import Decision
from toolmarshal.exchange import ENV, ExchangeError, TokenExchange, exchange_from_env, scope_for
from toolmarshal.http_proxy import main, make_handler


class FakeIdp(BaseHTTPRequestHandler):
    status: ClassVar[int] = 200
    reply: ClassVar[Any] = None
    seen: ClassVar[list[tuple[str, dict[str, str]]]] = []

    def log_message(self, format: str, *args: object) -> None:
        pass

    def do_POST(self) -> None:
        raw = self.rfile.read(int(self.headers["Content-Length"])).decode()
        form = {k: v[0] for k, v in parse_qs(raw).items()}
        type(self).seen.append((self.headers["Authorization"], form))
        reply = self.reply
        if reply is None:
            reply = {"access_token": f"swapped:{form['scope']}", "token_type": "Bearer"}
        body = reply if isinstance(reply, bytes) else json.dumps(reply).encode()
        self.send_response(self.status)
        self.send_header("Location", "http://127.0.0.1:1/elsewhere")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Upstream(BaseHTTPRequestHandler):
    seen: ClassVar[list[list[str]]] = []

    def log_message(self, format: str, *args: object) -> None:
        pass

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        type(self).seen.append(self.headers.get_all("Authorization") or [])
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_GET = do_POST


def _serve(handler: type[BaseHTTPRequestHandler]) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture
def idp() -> Iterator[TokenExchange]:
    FakeIdp.status, FakeIdp.reply, FakeIdp.seen = 200, None, []
    server = _serve(FakeIdp)
    url = f"http://127.0.0.1:{server.server_port}/token"
    yield TokenExchange(url, "tool marshal", "s:cret", "billing-mcp")
    server.shutdown()


@pytest.fixture
def proxy(idp: TokenExchange) -> Iterator[int]:
    Upstream.seen = []
    upstream = _serve(Upstream)
    server = _serve(
        make_handler(f"http://127.0.0.1:{upstream.server_port}/mcp", exchange=idp),
    )
    yield server.server_port
    server.shutdown()
    upstream.shutdown()


def _send(
    port: int, body: object = None, auth: str | None = "Bearer user-token", method: str = "POST"
) -> tuple[int, str | None, bytes]:
    conn = HTTPConnection("127.0.0.1", port, timeout=5)
    data = json.dumps(body).encode() if body is not None else None
    conn.request(method, "/mcp", data, {"authorization": auth} if auth is not None else {})
    resp = conn.getresponse()
    out = resp.status, resp.getheader("WWW-Authenticate"), resp.read()
    conn.close()
    return out


def _call(tool: object = "refund") -> dict[str, object]:
    return {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool}}


def test_tool_call_reaches_upstream_with_a_tool_token_only(proxy: int) -> None:
    assert _send(proxy, _call())[0] == 200
    assert Upstream.seen == [["Bearer swapped:tool:refund"]]


def test_exchange_request_follows_rfc_8693(proxy: int) -> None:
    _send(proxy, _call())
    auth, form = FakeIdp.seen[0]
    assert base64.b64decode(auth.removeprefix("Basic ")) == b"tool+marshal:s%3Acret"
    assert form == {
        "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
        "subject_token": "user-token",
        "subject_token_type": "urn:ietf:params:oauth:token-type:access_token",
        "requested_token_type": "urn:ietf:params:oauth:token-type:access_token",
        "audience": "billing-mcp",
        "scope": "tool:refund",
    }


@pytest.mark.parametrize("method", ["POST", "GET"])
def test_other_requests_get_a_connect_only_token(proxy: int, method: str) -> None:
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"} if method == "POST" else None
    assert _send(proxy, body, method=method)[0] == 200
    assert Upstream.seen == [["Bearer swapped:mcp:connect"]]


def test_body_that_is_not_json_gets_no_tool_scope(proxy: int) -> None:
    conn = HTTPConnection("127.0.0.1", proxy, timeout=5)
    conn.request("POST", "/mcp", b"not json", {"Authorization": "Bearer user-token"})
    assert conn.getresponse().status == 200
    conn.close()
    assert Upstream.seen == [["Bearer swapped:mcp:connect"]]


def test_anonymous_non_tool_request_is_forwarded_without_a_token(proxy: int) -> None:
    assert _send(proxy, {"method": "initialize"}, auth=None)[0] == 200
    assert Upstream.seen == [[]]
    assert FakeIdp.seen == []


@pytest.mark.parametrize("auth", [None, "Basic dXNlcjpwdw==", "Bearer "])
def test_tool_call_without_a_bearer_token_is_401(proxy: int, auth: str | None) -> None:
    status, challenge, _ = _send(proxy, _call(), auth=auth)
    assert (status, challenge) == (401, "Bearer")
    assert Upstream.seen == []


@pytest.mark.parametrize(
    ("status", "reply", "expected"),
    [
        (400, {"error": "invalid_grant"}, 401),
        (400, {"error": "invalid_scope"}, 403),
        (401, {"error": "invalid_client"}, 502),
        (500, b"oops", 502),
        (302, {}, 502),
        (200, b"not json", 502),
        (200, [], 502),
        (200, {"token_type": "Bearer"}, 502),
        (200, {"access_token": "a b", "token_type": "Bearer"}, 502),
        (200, {"access_token": "t", "token_type": "N_A"}, 502),
    ],
)
def test_nothing_is_forwarded_when_the_exchange_fails(
    proxy: int,
    status: int,
    reply: object,
    expected: int,
    capsys: pytest.CaptureFixture[str],
) -> None:
    FakeIdp.status, FakeIdp.reply = status, reply
    assert _send(proxy, _call())[0] == expected
    assert Upstream.seen == []
    assert "user-token" not in capsys.readouterr().err


def test_tool_name_with_a_space_cannot_ask_for_two_scopes(proxy: int) -> None:
    assert _send(proxy, _call("refund admin"))[0] == 403
    assert FakeIdp.seen == []


@pytest.mark.parametrize("body", [[_call()], _call(7)], ids=["batch", "malformed"])
def test_calls_without_a_single_tool_are_blocked_without_a_policy(proxy: int, body: object) -> None:
    assert b"error" in _send(proxy, body)[2]
    assert FakeIdp.seen == []
    assert Upstream.seen == []


def test_denied_call_is_never_exchanged(idp: TokenExchange) -> None:
    server = _serve(
        make_handler("http://127.0.0.1:1", lambda _r: Decision(False, "no"), idp),
    )
    try:
        assert b"denied by policy" in _send(server.server_port, _call())[2]
        assert FakeIdp.seen == []
    finally:
        server.shutdown()


def test_unreachable_token_endpoint_is_502() -> None:
    exchange = TokenExchange("http://localhost:1/token", "id", "secret", "aud", timeout=1)
    with pytest.raises(ExchangeError) as error:
        exchange("user-token", None)
    assert error.value.status == 502


@pytest.mark.parametrize("url", ["http://idp.example.test/token", "file:///etc/passwd", "idp"])
def test_clear_text_token_endpoint_is_refused(url: str) -> None:
    with pytest.raises(ValueError, match="https"):
        TokenExchange(url, "id", "secret", "aud")


def test_secret_is_not_in_repr() -> None:
    exchange = TokenExchange("https://idp.example.test", "id", "hunter2", "aud")
    assert "hunter2" not in repr(exchange)


def test_scope_is_prefixed() -> None:
    assert scope_for("mcp:connect") == "tool:mcp:connect"


def test_env_needs_all_four_or_none(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ENV:
        monkeypatch.delenv(name, raising=False)
    assert exchange_from_env() is None
    monkeypatch.setenv(ENV[0], "https://idp.example.test/token")
    with pytest.raises(ValueError, match="or none"):
        exchange_from_env()
    with pytest.raises(SystemExit):
        main(["http://127.0.0.1:1", "--port", "0"])
    for name in ENV[1:]:
        monkeypatch.setenv(name, "x")
    assert exchange_from_env() == TokenExchange("https://idp.example.test/token", "x", "x", "x")
