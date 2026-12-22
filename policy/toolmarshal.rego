package toolmarshal

import rego.v1

default allow := false

allow if {
	input.tool in data.agents[input.agent]
	count(violations) == 0
}

# Every violation names the argument. A constrained argument that is missing or has the wrong type is a violation.
violations contains msg if {
	some arg, _ in data.constraints[input.tool].max
	not number_arg(arg)
	msg := sprintf("%s must be a number", [arg])
}

violations contains msg if {
	some arg, _ in data.constraints[input.tool].min
	not number_arg(arg)
	msg := sprintf("%s must be a number", [arg])
}

violations contains msg if {
	some arg, limit in data.constraints[input.tool].max
	input.arguments[arg] > limit
	msg := sprintf("%s above limit %v", [arg, limit])
}

violations contains msg if {
	some arg, limit in data.constraints[input.tool].min
	input.arguments[arg] < limit
	msg := sprintf("%s below limit %v", [arg, limit])
}

violations contains msg if {
	some arg, globs in data.constraints[input.tool].path_globs
	not path_ok(arg, globs)
	msg := sprintf("%s outside allowed paths", [arg])
}

violations contains msg if {
	some arg, domains in data.constraints[input.tool].domains
	not domain_ok(arg, domains)
	msg := sprintf("%s host not allowed", [arg])
}

# After untrusted content, only the tools listed in tainted_allowed stay usable.
violations contains msg if {
	object.get(input, "tainted", false) != false
	not input.tool in data.tainted_allowed
	msg := sprintf("%s not allowed after untrusted content", [input.tool])
}

number_arg(arg) if is_number(input.arguments[arg])

path_ok(arg, globs) if {
	path := input.arguments[arg]
	is_string(path)
	not contains(path, "..")
	not contains(path, "%")
	some g in globs
	glob.match(g, ["/"], path)
}

domain_ok(arg, domains) if {
	url := input.arguments[arg]
	is_string(url)
	m := regex.find_all_string_submatch_n(`^https://([a-z0-9.-]+)(?::[0-9]+)?(?:[/?#]|$)`, url, 1)
	some d in domains
	m[0][1] == d
}

domain_ok(arg, domains) if {
	url := input.arguments[arg]
	is_string(url)
	m := regex.find_all_string_submatch_n(`^https://([a-z0-9.-]+)(?::[0-9]+)?(?:[/?#]|$)`, url, 1)
	some d in domains
	endswith(m[0][1], concat("", [".", d]))
}
