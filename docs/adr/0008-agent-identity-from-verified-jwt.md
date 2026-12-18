# 0008 Agent identity from a verified JWT

- Status: accepted
- Date: 2026-12-09

## Context

The AuthZEN endpoint trusted `subject.id` from the request body, so any caller could claim to be any agent. ADR 0006 said anything wider than localhost needs a token check first. MCP authorisation is built on OAuth 2.1 bearer tokens, which are usually JWTs signed by an authorisation server.

## Decision

When `TOOLMARSHAL_JWT_JWKS_URL`, `TOOLMARSHAL_JWT_ISSUER` and `TOOLMARSHAL_JWT_AUDIENCE` are all set, `POST /access/v1/evaluation` needs `Authorization: Bearer <jwt>`. Without all three set, behaviour is unchanged. Setting only some of them is a startup error.

- Verified with PyJWT: signature from the JWKS, algorithms limited to RS256 and ES256, and `exp`, `iss`, `aud` and `sub` all required. Any failure is 401 with `WWW-Authenticate: Bearer` and a generic body.
- Identity comes from the token. `sub` is the agent. If an `act` claim (RFC 8693) with its own `sub` is present, `act.sub` is the agent and `sub` is the user. An `act` claim that is malformed or has no `sub` is a failure, so a delegation never silently becomes a plain agent token.
- The token identity replaces `subject.id` from the body. `Request` gains an optional `user`, and OPA receives `input.user` only when it is set.
- Discovery stays open.

## Consequences

- First runtime dependency (`pyjwt[crypto]`). Hand rolling signature checks is a worse risk than the dependency.
- Policies can now use `input.user`, but the shipped Rego does not yet. Rules per user need a data model for users and a later change.
- No scope or `azp` checks, and no token revocation or introspection. A stolen token works until `exp`.
- The proxies do not read tokens. The stdio proxy has no token channel, and the HTTP proxy would need to forward or validate the client's `Authorization` header. Left for a later item.
- JWKS fetches block the request thread when the cache is cold. A failed fetch denies.

## Alternatives considered

- HS256 with a shared secret using only the standard library: no dependency, but whoever can verify can also mint agents.
- Opaque tokens with introspection (RFC 7662): works without JWT parsing, but adds a network call per decision.
- Trust a gateway header such as `X-Agent-Id`: simple, but only safe when nothing else can reach the endpoint.
