# 0006 An AuthZEN endpoint in front of the OPA client

- Status: accepted
- Date: 2026-11-30

## Context

The proxies call OPA directly. A gateway cannot do that: it needs a standard way to ask "may this subject do this action on this resource". The OpenID AuthZEN Authorization API 1.0 defines one.

## Decision

`toolmarshal-authzen` serves `POST /access/v1/evaluation` and `GET /.well-known/authzen-configuration` on 127.0.0.1. An evaluation maps to the existing `Request`: `subject.id` is the agent, `action.name` is the tool, `context.arguments` is the argument object (default empty). `subject.type`, `subject.id`, `resource.type`, `resource.id` and `action.name` must be non empty strings. The answer is `{"decision": true|false}` and is produced by `check_opa`, so OPA failures deny.

- Malformed or oversized (over 64 KiB) requests get 400 `{"error": "bad request"}` and never reach OPA.
- `X-Request-ID` is echoed, or generated when absent.
- Bodies are generic. The reason goes to the server log only.

## Consequences

- One decision path for the proxies and for gateways, so rules cannot drift.
- The resource is validated but not used by policy yet. Resource aware rules need a Rego change and a new mapping.
- No authentication on the endpoint. It binds to localhost only. Anything wider needs a token check first (item 05).
- Single endpoint only. Batch evaluations and search APIs are not built.

## Alternatives considered

- Put the decision in each gateway's own plugin: no shared contract and one integration per gateway.
- Pass resource and subject through to Rego unchanged: more flexible, but ties policies to the wire format before the policy model has settled.
