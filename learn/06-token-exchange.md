# 06 Token exchange and delegation chains

## The problem

```mermaid
sequenceDiagram
    participant A as Agent
    participant P as Proxy
    participant M as MCP server
    participant B as Billing API
    A->>P: tools/call + user token (all scopes)
    P->>M: same token
    M->>B: same token
    Note over M,B: a bad or hacked server can now do anything the user can
```

## The exchange

```mermaid
sequenceDiagram
    participant A as Agent
    participant P as toolmarshal-http (PEP)
    participant O as OPA
    participant IdP as Authorisation server
    participant M as MCP server
    A->>P: tools/call refund + user token
    P->>O: allowed?
    O-->>P: yes
    P->>IdP: grant=token-exchange, subject_token, audience, scope=tool:refund
    Note over P,IdP: proxy logs in with its own client id and secret
    IdP->>IdP: check the user token and what this client may ask for
    IdP-->>P: new token: one audience, one scope, short life
    P->>M: tools/call + new token
```

## Delegation chain

Each exchange can record who acted, with nested `act` claims. The newest actor is on the outside.

```mermaid
flowchart LR
    U["sub=alice"] --> A["sub=alice, act=support-bot"]
    A --> B["sub=alice, act={toolmarshal, act=support-bot}"]
```

RFC 8693 says only the outer `act` is used for access decisions. The inner ones are history for audit.

Delegation keeps both names (`sub` and `act`). Impersonation gives a token that looks exactly like the user's, and nobody downstream can tell an agent was involved.

## What happens to each request

```mermaid
flowchart TD
    R[request] --> T{tools/call?}
    T -- yes --> P{policy allows?}
    P -- no --> D[JSON-RPC error, no exchange]
    P -- yes --> H{Bearer token?}
    H -- no --> X[401]
    H -- yes --> S["exchange for tool:name"]
    T -- no --> H2{any token?}
    H2 -- no --> F[forward without one]
    H2 -- yes --> C["exchange for mcp:connect"]
    S -. fails .-> N[401, 403 or 502, nothing forwarded]
    C -. fails .-> N
```

## Why this design

- The proxy is the last place that sees the user's token, so the swap happens there.
- The tool name comes from the agent. It is checked before it goes into a space separated scope list, and prefixed so it cannot match a scope such as `admin`.
- `audience` limits where the token works, `scope` limits what it can do. You need both.
- Asking for no scope is not asking for nothing. The server may grant the original set.
- Redirects are off because the standard library would send the client secret on to the new address.
- No token cache. A cache must be keyed on user token and scope and must respect expiry, which is worth it only once latency is measured.

## Check yourself

1. Why is forwarding the user's token a problem if the MCP server is your own?
   Answer: the server, its logs and its dependencies all hold a credential that works on other services.
2. A tool is named `read admin`. What would happen without the check?
   Answer: the scope string would be `tool:read admin`, which asks for two scopes, the second one `admin`.
3. The authorisation server answers `invalid_scope`. What does the client get, and what reaches the MCP server?
   Answer: 403, and nothing reaches the server.
4. Why does a denied call never cause an exchange?
   Answer: a token that exists can leak. The policy is checked first, so none is created.
5. What still works for an attacker who steals an exchanged token?
   Answer: that one scope at that one audience until it expires.
