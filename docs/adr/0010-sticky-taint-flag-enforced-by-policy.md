# 0010 A sticky taint flag, enforced by policy

- Status: accepted
- Date: 2026-12-23

## Context

A web page, email or file that an agent reads can contain instructions, and the model may follow them. No filter catches this reliably. An agent that reads untrusted content, holds private data and can send data out (the lethal trifecta) can be made to leak it.

## Decision

The proxy remembers that untrusted content may have reached the agent, and the policy gets stricter from then on.

- `TOOLMARSHAL_TRUSTED_TOOLS` names the tools whose results are trusted, comma separated. Set and empty means none. Unset means no taint tracking. It needs `TOOLMARSHAL_OPA_URL`.
- Forwarding a `tools/call` for any other tool, a `resources/read`, a `prompts/get` or a message that is not JSON sets the flag. A tool nobody listed therefore taints.
- The flag is set when the request is forwarded, not when the result returns. The proxy does not read responses.
- There is one flag per proxy process, and it is never cleared. A per session flag keyed on `Mcp-Session-Id` could be shed by a client that drops or changes the header.
- OPA receives `input.tainted`. The shipped Rego then allows only the tools in `data.tainted_allowed`. Any value other than `false` counts as tainted.
- The AuthZEN endpoint takes `context.tainted` from the gateway. A value that is not a boolean is a bad request.

## Consequences

- After one untrusted read, risky tools stay blocked until the proxy restarts. That is blunt.
- All clients of one HTTP proxy share the flag. Run one proxy per agent.
- A custom Rego policy that ignores `input.tainted` gets no protection.
- A tool in `tainted_allowed` that can send data out reopens the leak.
- Not covered: tool descriptions from `tools/list`, content the server pushes (sampling, elicitation, notifications) and content that reaches the agent without passing the proxy, such as the user's prompt or another MCP server.

## Alternatives considered

- Scan results for injected instructions: a classifier can be talked around, and a miss is silent.
- Track which value came from where, as CaMeL does: much finer, but it needs control of the agent's planner. A proxy only sees calls.
- List the untrusted tools instead of the trusted ones: less to configure, but a forgotten tool stays clean.
