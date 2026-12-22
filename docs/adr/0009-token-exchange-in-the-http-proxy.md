# 0009 Token exchange in the HTTP proxy

- Status: accepted
- Date: 2026-12-23

## Context

The HTTP proxy forwarded the client's `Authorization` header unchanged, so every MCP server behind it held a token that also worked elsewhere with all of the user's scopes. MCP authorisation forbids this token passthrough. RFC 8693 lets a client swap a token at the authorisation server for one with a narrower audience and scope.

## Decision

When the four `TOOLMARSHAL_EXCHANGE_*` variables (URL, client id, client secret, audience) are set, `toolmarshal-http` never forwards the client's token. Setting only some of them is a startup error.

- A `tools/call` is exchanged for scope `tool:<name>`. It needs a Bearer token.
- Any other request carrying a token is exchanged for scope `mcp:connect`. A request without a token is forwarded without one.
- The scope is always sent. Without it the server may copy every scope of the original token.
- The `tool:` prefix stops a tool named like a real scope from asking for it. Tool names that are not a single RFC 6749 scope token are refused, so a space cannot request two scopes.
- Batched and malformed calls are blocked even without OPA, because they have no single scope.
- If the exchange fails, nothing is forwarded: 401 for a bad user token, 403 for a refused scope or audience, 502 for everything else.
- The policy decision comes first, so a denied call never gets a token.
- The token endpoint must be https, or http on loopback. Redirects are not followed, so the client secret stays with that endpoint.

## Consequences

- One extra round trip for every request that carries a token. There is no cache yet.
- The authorisation server must know the `tool:<name>` and `mcp:connect` scopes and allow this client to exchange.
- Lifetime is set by the authorisation server. The proxy does not check `expires_in`, so "short lived" is its configuration.
- The proxy does not verify the incoming token. The authorisation server does that when it exchanges it.
- No `actor_token`. The server sees the proxy as the client and decides whether to add an `act` claim.
- The stdio proxy has no token channel and is unchanged. The proxies still do not pass the token identity to OPA.

## Alternatives considered

- Forward the client token: no work, and the confused deputy problem stays.
- Mint tokens inside toolmarshal: it would become an authorisation server, with signing keys to protect.
- One downstream token from client credentials: loses the user from the delegation chain.
- Exchange only on `tools/call`: the other requests would still pass the user's token through.
