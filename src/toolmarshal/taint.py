"""Taint flag: once content from outside may have reached the agent, policy gets stricter."""

import json
from collections.abc import Collection
from typing import Any

# Besides tools/call, these hand server content to the agent.
_CONTENT_METHODS = {"resources/read", "prompts/get"}


class Taint:
    """A sticky flag, set by any request whose answer is not known to be trusted."""

    def __init__(self, trusted_tools: Collection[str]) -> None:
        """Only results of ``trusted_tools`` leave the session clean."""
        self._trusted = frozenset(trusted_tools)
        # ponytail: one flag per proxy process, never cleared; per session needs an id
        # the client cannot drop or change
        self.seen = False

    def observe(self, raw: bytes) -> None:
        """Set the flag if forwarding ``raw`` can bring untrusted content back."""
        if not raw.strip():
            return
        try:
            msg: Any = json.loads(raw)
        except ValueError:
            self.seen = True  # the server may parse what we cannot
            return
        for item in msg if isinstance(msg, list) else [msg]:
            if isinstance(item, dict) and self._brings_content(item):
                self.seen = True

    def _brings_content(self, msg: dict[str, Any]) -> bool:
        if msg.get("method") in _CONTENT_METHODS:
            return True
        if msg.get("method") != "tools/call":
            return False
        params = msg.get("params")
        name = params.get("name") if isinstance(params, dict) else None
        return not (isinstance(name, str) and name in self._trusted)
