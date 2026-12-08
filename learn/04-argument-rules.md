# 04 Argument rules in Rego

## Two questions, not one

```mermaid
flowchart TD
    R[request: agent, tool, arguments] --> A{tool in agent's list?}
    A -- no --> D[deny]
    A -- yes --> V{any violation?}
    V -- yes --> D
    V -- no --> OK[allow]
```

The second question is new. `violations` is a set of messages, and `allow` needs it to be empty.

## How a violation is found

```mermaid
sequenceDiagram
    participant O as OPA
    participant C as data.constraints[tool]
    participant I as input.arguments
    O->>C: which arguments are constrained?
    C-->>O: amount: max 100
    O->>I: amount
    I-->>O: 500
    Note over O: 500 > 100, add "amount above limit 100"
    O->>I: path (constrained but absent)
    I-->>O: undefined
    Note over O: not number_arg(path) holds, add a violation
```

## The three constraint kinds

| Kind | Data | Rule |
|---|---|---|
| `max` | `"refund": {"max": {"amount": 100}}` | argument is a number and not above the limit |
| `path_globs` | `"read_file": {"path_globs": {"path": ["/workspace/**"]}}` | string, no `..`, matches a glob |
| `domains` | `"fetch": {"domains": {"url": ["example.com"]}}` | `https`, host equals the domain or ends with `.domain` |

## The trap: undefined in a negation

`not f(input.arguments[arg])` looks right. When the argument is missing, `input.arguments[arg]` is undefined, so the whole call is undefined, `not` of undefined is not true, and the violation never fires. A missing argument would be allowed.

The fix is to pass the argument name and read it inside the helper, where a failed lookup makes the helper false and `not helper` true. The tests `test_path_missing_denied` and `test_url_missing_denied` pin this.

## Testing policy

```mermaid
flowchart LR
    T[toolmarshal_test.rego] -- opa test policy --> E[OPA evaluates each test_ rule]
    E --> P[PASS or FAIL per case]
```

- A test is a rule whose name starts with `test_`. It passes when the body holds.
- `with input as {...}` swaps the input for that one test.
- Deny tests are written as `not toolmarshal.allow with input as ...`.
- Write the attack cases, not only the happy path: `..`, a look-alike domain, `user@host` tricks, a wrong type, a missing argument.
- `opa check --strict policy` catches unused variables and imports.

## Why this design

- Limits live in `data.json`, rules in Rego. Changing a ceiling is a data change.
- Everything is denied by default: a constrained argument that is absent or of the wrong type is a violation, not a skip.
- Host checks use a strict pattern on the raw string. A general URL parser would accept more shapes, and every extra shape is a bypass to reason about.
- No Python change. The arguments were already in the OPA input since item 03.

## Check yourself

**Why does `https://example.com@evil.com/` fail the domain rule?**
After `https://` the pattern allows only host characters and then a port, `/`, `?` or `#`. The `@` stops the match, so there is no host and the rule denies. In a real URL the host would be `evil.com`.

**Why check for `..` before the glob?**
`/workspace/../etc/passwd` matches `/workspace/**` as plain text. The file server would resolve it to `/etc/passwd`.

**What does a tool with no entry in `constraints` get?**
Only the allowlist check. No argument rules apply.

**Why is a number sent as the string `"5"` denied for `max`?**
The comparison `"5" > 100` in Rego compares across types and is not a numeric check. Requiring a number removes that ambiguity.

**How do you know a deny test fails for the right reason?**
Run the matching allow case. `test_refund_at_limit_allowed` and `test_refund_above_limit_denied` differ only in the amount.
