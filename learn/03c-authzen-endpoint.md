# 03c The AuthZEN endpoint

## Who asks whom

```mermaid
sequenceDiagram
    participant G as Gateway (PEP)
    participant A as toolmarshal-authzen (PDP)
    participant O as OPA
    G->>A: POST /access/v1/evaluation, X-Request-ID: r1
    Note right of G: subject agent, action tool, context.arguments
    A->>A: validate and map to Request
    A->>O: input {agent, tool, arguments}
    O-->>A: true / false / error
    A-->>G: 200 {"decision": true|false}, X-Request-ID: r1
```

## What happens to one request

```mermaid
flowchart TD
    R[POST evaluation] --> P{path right?}
    P -- no --> N[404]
    P -- yes --> B{under 64 KiB and valid shape?}
    B -- no --> X[400 bad request]
    B -- yes --> Q[check_opa]
    Q --> D[200 decision]
    Q -. OPA down .-> F[200 decision false]
```

## Field mapping

```mermaid
flowchart LR
    S[subject.id] --> AG[agent]
    AC[action.name] --> T[tool]
    C[context.arguments] --> AR[arguments]
    RES[resource] -. checked, unused .-> X[ ]
```

## Discovery

`GET /.well-known/authzen-configuration` returns `policy_decision_point` and `access_evaluation_endpoint`, so a gateway only needs the base URL.

## Why this design

- PEP and PDP: the enforcement point (gateway or proxy) stops the call, the decision point only answers. AuthZEN is the standard question and answer between them, so any compliant gateway can use toolmarshal.
- A deny is HTTP 200 with `decision: false`. A 4xx or 5xx means the question itself failed, and callers should treat that as deny too.
- Generic error bodies: the caller learns the result, not how the policy is built.
- `X-Request-ID` lets one call be traced in the gateway and in this log.
- Localhost only, because nothing authenticates callers yet.

## Check yourself

1. Why is a denied request HTTP 200? A deny is a valid answer to a valid question. Errors are for broken questions.
2. What happens if OPA is down? `check_opa` denies, so the response is `decision: false`.
3. Why validate `resource` if no rule uses it? The spec requires it, and a later rule can rely on it being there.
4. Why must this not listen on all interfaces yet? Anyone who reaches it can ask questions, and there is no caller authentication until item 05.
5. What would you change to let policy see the resource? Pass it into the OPA input and extend the Rego, plus a mapping decision in an ADR.
