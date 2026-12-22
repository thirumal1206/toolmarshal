"""Streamable HTTP MCP proxy: forwards to one upstream endpoint, logs every tools/call."""

import argparse
import json
import sys
from http.client import HTTPConnection, HTTPSConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from toolmarshal.decision import Decision, Request
from toolmarshal.exchange import (
    Exchange,
    ExchangeError,
    exchange_from_env,
    swap_authorization,
)
from toolmarshal.proxy import (
    Decide,
    decider_from_env,
    enforce,
    log_if_tool_call,
    taint_from_env,
)
from toolmarshal.taint import Taint

# Hop-by-hop or recomputed by this proxy; everything else, Mcp-Session-Id included, passes.
_DROP = {"host", "connection", "keep-alive", "transfer-encoding", "content-length"}


def _allow(_request: Request) -> Decision:
    return Decision(allow=True, reason="no policy configured")


def _tool_name(body: bytes | None) -> str | None:
    """Name of the tool in a ``tools/call`` body that ``enforce`` has already let through."""
    try:
        msg = json.loads(body or b"")
    except ValueError:
        return None
    if isinstance(msg, dict) and msg.get("method") == "tools/call":
        return str(msg["params"]["name"])
    return None


def make_handler(
    upstream: str,
    decide: Decide | None = None,
    exchange: Exchange | None = None,
    taint: Taint | None = None,
) -> type[BaseHTTPRequestHandler]:
    """Build a handler for the upstream endpoint.

    ``decide`` blocks denied tool calls. ``exchange`` replaces the client's token.
    ``taint`` is shared by every client of this handler.
    """
    if exchange is not None and decide is None:
        decide = _allow  # still blocks batched and malformed calls, which have no single scope
    url = urlsplit(upstream)
    conn_cls = HTTPSConnection if url.scheme == "https" else HTTPConnection
    path = url.path or "/"

    class Handler(BaseHTTPRequestHandler):
        # HTTP/1.0: response ends when the connection closes, so SSE streams need no framing.
        protocol_version = "HTTP/1.0"

        def _forward(self) -> None:
            size = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(size) if size else None
            if body is not None and self.command == "POST":
                log_if_tool_call(body)
                if (denied := enforce(body, decide, taint=taint)) is not None:
                    self.send_response(200 if denied else 202)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(denied)))
                    self.end_headers()
                    self.wfile.write(denied)
                    return
            headers = {k: v for k, v in self.headers.items() if k.lower() not in _DROP}
            if exchange is not None and not self._swap_token(exchange, headers, body):
                return
            conn = conn_cls(url.netloc, timeout=300)
            try:
                conn.request(self.command, path, body, headers)
                resp = conn.getresponse()
            except OSError as exc:
                conn.close()
                self.log_error("upstream error: %s", exc)
                self.send_error(502, "upstream unreachable")
                return
            try:
                self.send_response(resp.status, resp.reason)
                for k, v in resp.getheaders():
                    if k.lower() not in _DROP:
                        self.send_header(k, v)
                self.end_headers()
                # read1 returns as soon as bytes arrive, so SSE events are not held back
                while chunk := resp.read1(65536):
                    self.wfile.write(chunk)
                    self.wfile.flush()
            except OSError as exc:
                self.log_error("stream closed: %s", exc)
            finally:
                conn.close()

        def _swap_token(
            self, exchange: Exchange, headers: dict[str, str], body: bytes | None
        ) -> bool:
            """Put an exchanged token in ``headers``, or answer the client and return False."""
            sent = self.headers.get("Authorization", "")
            for name in [n for n in headers if n.lower() == "authorization"]:
                del headers[name]
            tool = _tool_name(body) if self.command == "POST" else None
            if not sent and tool is None:
                return True  # nothing to leak: the upstream decides about anonymous requests
            try:
                headers["Authorization"] = swap_authorization(exchange, sent, tool)
            except ExchangeError as exc:
                self.log_error("token exchange refused: %s", exc)
                self.send_response(exc.status)
                if exc.status == 401:
                    self.send_header("WWW-Authenticate", "Bearer")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return False
            return True

        do_POST = do_GET = do_DELETE = _forward

    return Handler


def main(argv: list[str] | None = None) -> int:
    """Listen on localhost and proxy Streamable HTTP to the upstream MCP endpoint."""
    parser = argparse.ArgumentParser(prog="toolmarshal-http")
    parser.add_argument("upstream", help="upstream MCP endpoint, e.g. http://127.0.0.1:9000/mcp")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args(argv)
    try:
        exchange = exchange_from_env()
        taint = taint_from_env()
    except ValueError as exc:
        parser.error(str(exc))
    # Localhost only: MCP spec warns local servers bound wider are open to DNS rebinding.
    handler = make_handler(args.upstream, decider_from_env(), exchange, taint)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), handler)
    print(f"toolmarshal-http listening on 127.0.0.1:{server.server_port}", file=sys.stderr)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
