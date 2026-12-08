# 0007 Argument rules are Rego over per tool constraint data

- Status: accepted
- Date: 2026-12-07

## Context

The allowlist says which tool an agent may call. It does not say what the call may contain. A refund tool that takes any amount, a file tool that takes any path and a fetch tool that takes any URL are still open doors.

## Decision

`data.json` gains `constraints`, keyed by tool, with three constraint kinds: `max` (numeric ceiling per argument), `path_globs` (allowed globs per argument) and `domains` (allowed hosts per argument, subdomains included, `https` only). `toolmarshal.rego` collects `violations` and allows only when the tool is listed for the agent and there are none. A constrained argument that is missing or has the wrong type is a violation. Paths containing `..` are denied before the glob runs. Hosts are read from the URL with a strict pattern, so `https://example.com@evil.com/` and `https://evilexample.com/` do not match. No Python changes: the request already carries the arguments.

## Consequences

- Limits change in `data.json` without touching the rules; the rules are covered by `opa test` in `policy/toolmarshal_test.rego`, run by a pre-commit hook.
- Constraints are per tool, not per agent. Per agent limits arrive with identity in item 05.
- A tool with no entry in `constraints` has no argument checks. The allowlist still applies.
- The host pattern is lower case ASCII only. Internationalised and upper case hosts are denied, which is the safe side.
- Path checks are lexical. A symlink inside an allowed folder is the file server's problem, not the policy's.
- CI does not run `opa test` yet; that needs a workflow change, merged in the web UI.

## Alternatives considered

- Hard code each tool's rules in Rego: shorter, but every limit change becomes a rule change.
- Parse URLs in Python before asking OPA: splits the policy over two languages.
