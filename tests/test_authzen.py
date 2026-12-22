import json
import socket
import threading
from collections.abc import Iterator
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer

import pytest

from toolmarshal.authzen import (
    DEFAULT_PORT,
    DISCOVERY_PATH,
    EVALUATION_PATH,
    main,
    make_handler,
    parse,
)
from toolmarshal.decision import Decision, Request
from toolmarshal.identity import Identity

GOOD = {
    "subject": {"type": "agent", "id": "support-bot"},
    "resource": {"type": "tool", "id": "refund"},
    "action": {"name": "refund"},
    "context": {"arguments": {"amount": 5}},
}
seen: list[Request] = []


def _decide(request: Request) -> Decision:
    seen.append(request)
    return Decision(allow=request.tool == "refund", reason="because")


@pytest.fixture
def port() -> Iterator[int]:
    seen.clear()
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(_decide, "http://pdp.test/"))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_port
    server.shutdown()
    server.server_close()


def _call(
    port: int,
    method: str,
    path: str,
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, object], str | None]:
    conn = HTTPConnection("127.0.0.1", port)
    conn.request(method, path, body, headers or {})
    resp = conn.getresponse()
    data = json.loads(resp.read())
    conn.close()
    return resp.status, data, resp.getheader("X-Request-ID")


def test_allow_maps_fields_and_echoes_request_id(port: int) -> None:
    status, body, rid = _call(
        port, "POST", EVALUATION_PATH, json.dumps(GOOD).encode(), {"X-Request-ID": "abc"}
    )
    assert (status, body, rid) == (200, {"decision": True}, "abc")
    assert seen == [Request("refund", {"amount": 5}, agent="support-bot")]


def test_deny_body_is_generic_and_request_id_generated(port: int) -> None:
    doc = {**GOOD, "action": {"name": "delete_all"}}
    status, body, rid = _call(port, "POST", EVALUATION_PATH, json.dumps(doc).encode())
    assert (status, body) == (200, {"decision": False})
    assert rid


def test_arguments_default_to_empty(port: int) -> None:
    doc = {k: v for k, v in GOOD.items() if k != "context"}
    _call(port, "POST", EVALUATION_PATH, json.dumps(doc).encode())
    assert seen[0].arguments == {}


def test_discovery_document(port: int) -> None:
    status, body, _ = _call(port, "GET", DISCOVERY_PATH)
    assert status == 200
    assert body == {
        "policy_decision_point": "http://pdp.test",
        "access_evaluation_endpoint": "http://pdp.test" + EVALUATION_PATH,
    }


def test_unknown_paths_404(port: int) -> None:
    assert _call(port, "GET", "/nope")[0] == 404
    assert _call(port, "POST", "/nope", b"{}")[0] == 404


@pytest.mark.parametrize(
    "raw",
    [
        b"not json",
        b"[]",
        json.dumps({**GOOD, "subject": {"type": "agent"}}).encode(),
        json.dumps({**GOOD, "resource": "tool"}).encode(),
        json.dumps({**GOOD, "resource": {"type": "tool"}}).encode(),
        json.dumps({**GOOD, "action": {}}).encode(),
        json.dumps({**GOOD, "context": {"arguments": [1]}}).encode(),
        json.dumps({**GOOD, "context": "x"}).encode(),
    ],
    ids=[
        "bad-json",
        "array",
        "no-subject-id",
        "resource-not-object",
        "no-resource-id",
        "no-action",
        "args-not-object",
        "context-not-object",
    ],
)
def test_malformed_requests_are_400_and_never_reach_the_decider(port: int, raw: bytes) -> None:
    status, body, _ = _call(port, "POST", EVALUATION_PATH, raw)
    assert (status, body) == (400, {"error": "bad request"})
    assert not seen


def test_oversized_body_is_400(port: int) -> None:
    assert _call(port, "POST", EVALUATION_PATH, b" " * 70_000)[0] == 400
    assert not seen


def test_parse_returns_none_for_non_dict_subject() -> None:
    assert parse(json.dumps({**GOOD, "subject": "x"}).encode()) is None


def test_main_requires_opa_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TOOLMARSHAL_OPA_URL", raising=False)
    assert main(["--port", "0"]) == 2


def test_main_serves(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TOOLMARSHAL_OPA_URL", "http://127.0.0.1:1/x")

    def stop(self: ThreadingHTTPServer) -> None:
        raise SystemExit(0)

    monkeypatch.setattr(ThreadingHTTPServer, "serve_forever", stop)
    with pytest.raises(SystemExit):
        main(["--port", "0"])


@pytest.mark.parametrize("length", ["-1", "abc", "1.5", "+5"])
def test_bad_content_length_is_400_and_does_not_hang(port: int, length: str) -> None:
    with socket.create_connection(("127.0.0.1", port), timeout=3) as conn:
        head = f"POST {EVALUATION_PATH} HTTP/1.1\r\nHost: x\r\nContent-Length: {length}\r\n\r\n"
        conn.sendall(head.encode())
        assert conn.recv(100).startswith(b"HTTP/1.0 400")
    assert not seen


@pytest.mark.parametrize("bad_id", ["a" * 500, "has space", "semi;colon", "tab\there", "caf\u00e9"])
def test_unsafe_request_id_is_replaced(port: int, bad_id: str) -> None:
    body = json.dumps(GOOD).encode()
    _, _, rid = _call(port, "POST", EVALUATION_PATH, body, {"X-Request-ID": bad_id})
    assert rid is not None
    assert rid != bad_id
    assert len(rid) == 36


def test_safe_request_id_is_echoed(port: int) -> None:
    body = json.dumps(GOOD).encode()
    assert (
        _call(port, "POST", EVALUATION_PATH, body, {"X-Request-ID": "req-1.a_B"})[2] == "req-1.a_B"
    )


def test_default_port_is_not_opas() -> None:
    assert DEFAULT_PORT != 8181


@pytest.fixture
def secured_port() -> Iterator[int]:
    seen.clear()

    def authenticate(token: str) -> Identity | None:
        return Identity("support-bot", user="alice") if token == "good" else None  # noqa: S105

    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), make_handler(_decide, "http://pdp.test", authenticate)
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_port
    server.shutdown()
    server.server_close()


def test_token_identity_replaces_the_body_subject(secured_port: int) -> None:
    doc = {**GOOD, "subject": {"type": "agent", "id": "spoofed"}}
    status, body, _ = _call(
        secured_port,
        "POST",
        EVALUATION_PATH,
        json.dumps(doc).encode(),
        {"Authorization": "Bearer good"},
    )
    assert (status, body) == (200, {"decision": True})
    assert seen == [Request("refund", {"amount": 5}, agent="support-bot", user="alice")]


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer bad"},
        {"Authorization": "Basic good"},
        {"Authorization": "Bearer"},
    ],
    ids=["missing", "bad-token", "wrong-scheme", "no-token"],
)
def test_missing_or_bad_token_is_401(secured_port: int, headers: dict[str, str]) -> None:
    status, body, _ = _call(
        secured_port, "POST", EVALUATION_PATH, json.dumps(GOOD).encode(), headers
    )
    assert (status, body) == (401, {"error": "unauthorized"})
    assert not seen


def test_discovery_stays_open_when_secured(secured_port: int) -> None:
    assert _call(secured_port, "GET", DISCOVERY_PATH)[0] == 200


def test_main_rejects_partial_jwt_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TOOLMARSHAL_OPA_URL", "http://127.0.0.1:1/x")
    monkeypatch.setenv("TOOLMARSHAL_JWT_ISSUER", "https://idp.test")
    monkeypatch.delenv("TOOLMARSHAL_JWT_JWKS_URL", raising=False)
    monkeypatch.delenv("TOOLMARSHAL_JWT_AUDIENCE", raising=False)
    assert main(["--port", "0"]) == 2


def test_main_serves_with_jwt_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TOOLMARSHAL_OPA_URL", "http://127.0.0.1:1/x")
    monkeypatch.setenv("TOOLMARSHAL_JWT_JWKS_URL", "http://127.0.0.1:1/jwks")
    monkeypatch.setenv("TOOLMARSHAL_JWT_ISSUER", "https://idp.test")
    monkeypatch.setenv("TOOLMARSHAL_JWT_AUDIENCE", "toolmarshal")

    def stop(self: ThreadingHTTPServer) -> None:
        raise SystemExit(0)

    monkeypatch.setattr(ThreadingHTTPServer, "serve_forever", stop)
    with pytest.raises(SystemExit):
        main(["--port", "0"])
