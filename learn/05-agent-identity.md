# 05 Agent identity from JWT claims

## Who is asking

```mermaid
sequenceDiagram
    participant U as User
    participant A as Agent
    participant IdP as Authorisation server
    participant G as Gateway (PEP)
    participant M as toolmarshal (PDP)
    participant O as OPA
    U->>IdP: sign in, consent
    IdP-->>A: access token (JWT)
    A->>G: tools/call + Bearer token
    G->>M: POST /access/v1/evaluation + same token
    M->>IdP: fetch JWKS (cached)
    M->>M: verify signature, exp, iss, aud
    M->>O: input {agent, user, tool, arguments}
    O-->>M: allow or deny
    M-->>G: {"decision": true|false}
```

The token, not the request body, says who is calling. A body field can be written by anyone.

## Two shapes of token

```mermaid
flowchart TD
    T[verified claims] --> S{act claim?}
    S -- no --> P["agent = sub, user = none"]
    S -- yes --> Q{act.sub is a string?}
    Q -- yes --> D["agent = act.sub, user = sub"]
    Q -- no --> X[reject: 401]
```

RFC 8693 says `sub` is whoever the token is about and `act` is the party acting for them. So for "support-bot acting for alice": `sub=alice`, `act.sub=support-bot`.

## What is checked

```mermaid
flowchart LR
    A[Bearer token] --> B[signature via JWKS]
    B --> C[alg is RS256 or ES256]
    C --> D[exp not passed]
    D --> E[iss equals configured]
    E --> F[aud equals configured]
    F --> G[sub present]
    G --> OK[identity]
    B -. any failure .-> N[401, generic body]
    C -.-> N
    D -.-> N
    E -.-> N
    F -.-> N
    G -.-> N
```

## Why this design

- Asymmetric algorithms only. With HS256 the verifier holds the signing secret, so a compromised verifier can mint tokens. The `alg` list is passed to the library so a token cannot choose its own (the old `alg: none` and RS-to-HS confusion attacks).
- `aud` matters: a token issued for another service must not work here (the confused deputy problem). MCP's authorisation spec requires servers to check the audience for this reason.
- Required claims are listed explicitly. By default a library accepts a token with no `exp`.
- Identity replaces the body subject rather than being compared to it. One source of truth, nothing to disagree.
- Fails closed: JWKS down, key not found, garbage token all give 401.
- Opt in by env vars, like enforcement in ADR 0005, so existing local use keeps working.

## Check yourself

1. A token has `sub=alice` and no `act`. Which agent does OPA see?
   Answer: `alice`. Without `act`, `sub` is the agent, and `user` is not sent.
2. Why is a missing `exp` rejected?
   Answer: a token that never expires is a permanent credential. The library does not require `exp` unless told to.
3. Why does an `act` claim without `sub` give 401 instead of falling back to `sub`?
   Answer: the caller meant delegation. Treating it as a plain agent token would name the user as the agent and could grant the user's rights to the wrong party.
4. What does an attacker with a stolen token still get?
   Answer: everything until `exp`. There is no revocation here, which is why tokens should be short lived (item 06 swaps for per tool tokens).
5. Why does the proxy not read tokens yet?
   Answer: stdio has no header channel. HTTP needs a choice between forwarding the client's token and validating it at the proxy, which is its own decision.
