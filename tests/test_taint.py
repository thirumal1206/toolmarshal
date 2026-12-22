import io
import json
import threading
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from toolmarshal import http_proxy
from toolmarshal.authzen import parse
from toolmarshal.decision import Decision, Request
from toolmarshal.proxy import OPA_ENV, TRUSTED_ENV, enforce, main, taint_from_env
from toolmarshal.taint import Taint


def _msg(method: str, **params: object) -> bytes:
    return json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()


def _call(name: str) -> bytes:
    return _msg("tools/call", name=name)


@pytest.mark.parametrize(
    "raw",
    [
        _call("fetch"),
        _msg("tools/call"),
        _msg("resources/read", uri="file:///x"),
        _msg("prompts/get", name="p"),
        b"[" + _msg("resources/read") + b"]",
        b"not json",
    ],
    ids=["untrusted-tool", "no-name", "resource", "prompt", "batch", "unparseable"],
)
def test_content_from_outside_sets_the_flag(raw: bytes) -> None:
    taint = Taint(["search"])
    taint.observe(raw)
    assert taint.seen


@pytest.mark.parametrize(
    "raw",
    [_call("search"), _msg("tools/list"), _msg("initialize"), b"\n", b"42"],
    ids=["trusted-tool", "list", "initialize", "blank", "scalar"],
)
def test_clean_traffic_leaves_the_flag_unset(raw: bytes) -> None:
    taint = Taint(["search"])
    taint.observe(raw)
    assert not taint.seen


def test_calls_after_untrusted_content_are_marked_tainted() -> None:
    seen: list[bool] = []

    def decide(request: Request) -> Decision:
        seen.append(request.tainted)
        return Decision(allow=True, reason="ok")

    taint, log = Taint([]), io.StringIO()
    for _ in range(3):
        enforce(_call("fetch"), decide, log, taint)
    assert seen == [False, True, True]
    assert log.getvalue().count("session tainted") == 1


def test_denied_call_does_not_taint() -> None:
    taint = Taint([])
    enforce(_call("fetch"), lambda _r: Decision(False, "no"), io.StringIO(), taint)
    assert not taint.seen


def test_http_proxy_keeps_the_flag_across_requests() -> None:
    seen: list[bool] = []

    class Upstream(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

        def do_POST(self) -> None:
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            self.end_headers()

    def decide(request: Request) -> Decision:
        seen.append(request.tainted)
        return Decision(allow=True, reason="ok")

    upstream = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
    url = f"http://127.0.0.1:{upstream.server_port}/mcp"
    proxy = ThreadingHTTPServer(
        ("127.0.0.1", 0), http_proxy.make_handler(url, decide, taint=Taint([]))
    )
    for server in (upstream, proxy):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        for session in ("a", "b"):  # a new session id must not shed the flag
            conn = HTTPConnection("127.0.0.1", proxy.server_port, timeout=5)
            conn.request("POST", "/mcp", _call("fetch"), {"Mcp-Session-Id": session})
            assert conn.getresponse().status == 200
            conn.close()
        assert seen == [False, True]
    finally:
        proxy.shutdown()
        upstream.shutdown()


def test_taint_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(TRUSTED_ENV, raising=False)
    assert taint_from_env() is None
    monkeypatch.setenv(OPA_ENV, "http://127.0.0.1:1")
    monkeypatch.setenv(TRUSTED_ENV, "search, read_file")
    taint = taint_from_env()
    assert taint is not None
    taint.observe(_call("read_file"))
    assert not taint.seen


def test_taint_without_a_policy_is_a_startup_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv(OPA_ENV, raising=False)
    monkeypatch.setenv(TRUSTED_ENV, "")
    assert main(["true"]) == 2
    with pytest.raises(SystemExit):
        http_proxy.main(["http://127.0.0.1:1", "--port", "0"])
    assert OPA_ENV in capsys.readouterr().err


def _evaluation(**context: object) -> bytes:
    return json.dumps(
        {
            "subject": {"type": "agent", "id": "support-bot"},
            "resource": {"type": "tool", "id": "refund"},
            "action": {"name": "refund"},
            "context": context,
        }
    ).encode()


@pytest.mark.parametrize("tainted", [True, False])
def test_authzen_reads_the_flag_from_the_context(tainted: bool) -> None:
    request = parse(_evaluation(tainted=tainted))
    assert request is not None
    assert request.tainted is tainted


@pytest.mark.parametrize("tainted", ["false", 0, None])
def test_authzen_refuses_a_flag_that_is_not_a_boolean(tainted: object) -> None:
    assert parse(_evaluation(tainted=tainted)) is None
