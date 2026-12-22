# toolmarshal

A policy firewall for agent tool calls, in early development. The aim is to decide whether *this agent* may call *this tool* with *these arguments* right now, before the call reaches the MCP server.

Today it logs tool calls and has the first decision engine. It does not block anything yet. See [What works today](#what-works-today).

## Why

Guardrail libraries mostly inspect text, and gateways mostly route traffic. toolmarshal focuses on the authorisation question for tool calls: who is the agent, on whose behalf, which tool, which arguments, how much budget is left, and did untrusted content shape the request. The [OWASP Top 10 for Agentic Applications](https://genai.owasp.org/2025/12/09/owasp-top-10-for-agentic-applications-the-benchmark-for-agentic-security-in-the-age-of-autonomous-ai/) (December 2025) lists tool misuse (ASI02) and identity and privilege abuse (ASI03) among its ten risks. The [MCP roadmap](https://modelcontextprotocol.io/development/roadmap) names agent identity and enterprise ready security as a priority area.

toolmarshal is not meant to replace a gateway. The plan is to plug into one as a policy decision point that speaks the OpenID AuthZEN API, the way admission controllers plug into Kubernetes (backlog items 03c and 12).

## Position

Other open source tools already ship coding agent hooks, budgets and approval flows, so budgets, approvals and dry run stay minimal here and come last. The planned focus is an OPA based decision point with a standard AuthZEN endpoint, delegated identity (acting on behalf of a user), token exchange, taint tracking and a tested Rego policy pack.

## Target architecture

This is where the project is heading. The [backlog](BACKLOG.md) says which parts exist.

```mermaid
sequenceDiagram
    participant A as Agent
    participant G as Gateway
    participant T as toolmarshal
    participant P as Policy (Rego)
    participant M as MCP server
    A->>G: tools/call refund(order, 500)
    G->>T: AuthZEN evaluation (subject, tool, args, context)
    T->>P: evaluate
    P-->>T: deny: amount > 100 needs approval
    T-->>G: deny + reason (audit log, OTel span)
    G-->>A: blocked
    Note over T,M: on allow: mint short lived scoped token, forward
```

## What works today

- A stdio proxy and an HTTP proxy that sit in front of an MCP server and log every `tools/call`. Other traffic passes through unchanged.
- A decision function with a static allowlist, and one backed by OPA. The OPA version sends the agent, tool and arguments to an OPA server and denies on any error or odd reply. The Rego policy is a per agent tool allowlist plus argument rules per tool: numeric limits, path globs and host allowlists (see `policy/`, tested with `opa test policy`).
- Set `TOOLMARSHAL_OPA_URL` (for example `http://127.0.0.1:8181/v1/data/toolmarshal/allow`) and both proxies ask OPA before forwarding a `tools/call`. A denied call gets a JSON-RPC error and never reaches the server. If OPA is down or the call is malformed, it is denied too. Without the variable the proxies only log. Proxy calls still run as agent `anonymous`.
- `toolmarshal-authzen` serves `POST /access/v1/evaluation` and the discovery document on localhost, and decides through the same OPA call (needs `TOOLMARSHAL_OPA_URL`). The subject id is the agent, the action name is the tool and `context.arguments` holds the arguments. A gateway can call it as its policy decision point.
- Set `TOOLMARSHAL_JWT_JWKS_URL`, `TOOLMARSHAL_JWT_ISSUER` and `TOOLMARSHAL_JWT_AUDIENCE` and the AuthZEN endpoint requires a Bearer JWT. The agent comes from the token, and a token with an `act` claim makes `sub` the user the agent acts for. OPA sees `input.user`. The proxies do not read tokens yet.
- Set `TOOLMARSHAL_EXCHANGE_URL`, `TOOLMARSHAL_EXCHANGE_CLIENT_ID`, `TOOLMARSHAL_EXCHANGE_CLIENT_SECRET` and `TOOLMARSHAL_EXCHANGE_AUDIENCE` and `toolmarshal-http` swaps the client's token (RFC 8693) before forwarding. A `tools/call` gets a token scoped to `tool:<name>`, other requests get `mcp:connect`, and the client's own token never reaches the server. If the exchange fails, nothing is forwarded.
- Set `TOOLMARSHAL_TRUSTED_TOOLS` (for example `read_file,search`) and the proxies track taint. Once any other tool, a resource or a prompt has been requested, OPA gets `input.tainted` and the shipped policy allows only the tools in `tainted_allowed`. The flag lasts until the proxy restarts. A gateway using the AuthZEN endpoint sends `context.tainted` itself.
- Not built yet: spend budgets, human approval, OpenTelemetry audit and gateway integration.

## Status

Early development, not ready for production use. Progress is tracked in [BACKLOG.md](BACKLOG.md).
