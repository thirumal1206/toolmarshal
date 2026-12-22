package toolmarshal_test

import rego.v1

import data.toolmarshal

bot(tool, args) := {"agent": "support-bot", "tool": tool, "arguments": args}

test_listed_tool_without_constraints_allowed if toolmarshal.allow with input as bot("search", {"q": "x"})

test_unlisted_tool_denied if not toolmarshal.allow with input as bot("delete", {})

test_unknown_agent_denied if not toolmarshal.allow with input as {"agent": "who", "tool": "search", "arguments": {}}

test_refund_at_limit_allowed if toolmarshal.allow with input as bot("refund", {"amount": 100})

test_refund_above_limit_denied if not toolmarshal.allow with input as bot("refund", {"amount": 100.01})

test_refund_missing_amount_denied if not toolmarshal.allow with input as bot("refund", {})

test_refund_string_amount_denied if not toolmarshal.allow with input as bot("refund", {"amount": "5"})

test_path_inside_workspace_allowed if toolmarshal.allow with input as bot("read_file", {"path": "/workspace/a/b.txt"})

test_path_outside_denied if not toolmarshal.allow with input as bot("read_file", {"path": "/etc/passwd"})

test_path_traversal_denied if not toolmarshal.allow with input as bot("read_file", {"path": "/workspace/../etc/passwd"})

test_path_not_string_denied if not toolmarshal.allow with input as bot("read_file", {"path": ["/workspace/a"]})

test_exact_domain_allowed if toolmarshal.allow with input as bot("fetch", {"url": "https://example.com/x"})

test_subdomain_and_port_allowed if toolmarshal.allow with input as bot("fetch", {"url": "https://api.example.com:8443/x?q=1"})

test_lookalike_suffix_denied if not toolmarshal.allow with input as bot("fetch", {"url": "https://evilexample.com/"})

test_userinfo_trick_denied if not toolmarshal.allow with input as bot("fetch", {"url": "https://example.com@evil.com/"})

test_http_scheme_denied if not toolmarshal.allow with input as bot("fetch", {"url": "http://example.com/"})

test_violation_message_names_argument if "amount above limit 100" in toolmarshal.violations with input as bot("refund", {"amount": 500})

test_path_missing_denied if not toolmarshal.allow with input as bot("read_file", {})

test_url_missing_denied if not toolmarshal.allow with input as bot("fetch", {})

test_refund_negative_denied if not toolmarshal.allow with input as bot("refund", {"amount": -50})

test_refund_zero_allowed if toolmarshal.allow with input as bot("refund", {"amount": 0})

test_violation_message_for_negative if "amount below limit 0" in toolmarshal.violations with input as bot("refund", {"amount": -1})

test_percent_encoded_traversal_denied if not toolmarshal.allow with input as bot("read_file", {"path": "/workspace/%2e%2e/etc/passwd"})

tainted(tool, args, flag) := object.union(bot(tool, args), {"tainted": flag})

test_tainted_safe_tool_allowed if toolmarshal.allow with input as tainted("search", {}, true)

test_tainted_sink_denied if not toolmarshal.allow with input as tainted("refund", {"amount": 1}, true)

test_untainted_sink_allowed if toolmarshal.allow with input as tainted("refund", {"amount": 1}, false)

test_odd_taint_value_counts_as_tainted if not toolmarshal.allow with input as tainted("refund", {"amount": 1}, "no")

test_tainted_safe_tool_keeps_its_limits if not toolmarshal.allow with input as tainted("read_file", {"path": "/etc/passwd"}, true)
