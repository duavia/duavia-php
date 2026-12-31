package main

import (
	"slices"
	"strings"
)

type relation struct {
	table, parent, target string
	left, right           []string
	optional, owned       bool
}
type shape struct {
	def                        M
	key, root, tenant          string
	tables, identity, expected []string
	fields                     []M
	links                      []relation
	tenants                    map[string]string
}

func pathParts(value any) (string, string) {
	if pair := arr(value); len(pair) == 2 {
		return identifier(pair[0]), identifier(pair[1])
	}
	table, col, ok := strings.Cut(str(value), ".")
	admCheck(ok, "invalid-source")
	return identifier(table), identifier(col)
}
func shapeOf(d M) *shape {
	s := &shape{def: d, key: str(d["key"]), root: identifier(d["root"])}
	admCheck(syntaxKey.MatchString(s.key) && validTable(s.root), "object-key")
	id := obj(d["identity"])
	s.tenant = str(obj(id["tenant"])["column"])
	if s.tenant != "" {
		identifier(s.tenant)
	}
	used := map[string]bool{}
	for _, k := range apiStrings(id["localKey"]) {
		identifier(k)
		admCheck(!used[k], "invalid-identity")
		used[k] = true
		if k != s.tenant {
			s.identity = append(s.identity, k)
		}
	}
	admCheck(len(s.identity) > 0, "invalid-identity")
	s.tenants = map[string]string{s.root: s.tenant}
	s.tables = []string{s.root}
	fields := apiFields(d)
	admCheck(fields["id"]["mapping"] == s.key, "public-identity")
	used = map[string]bool{}
	for _, v := range arr(d["fields"]) {
		f := obj(v)
		key := strings.ToLower(identifier(f["key"]))
		admCheck(!used[key], "duplicate-field")
		used[key] = true
		s.fields = append(s.fields, f)
	}
	pending := []relation{}
	for _, v := range arr(d["relations"]) {
		spec := obj(v)
		r := relation{table: identifier(spec["table"]), target: str(spec["object"]), optional: yes(spec["optional"]), owned: yes(spec["owned"])}
		admCheck(validTable(r.table), "reserved-table")
		for _, p := range arr(spec["on"]) {
			pair := arr(p)
			admCheck(len(pair) == 2, "invalid-join")
			parent, left := pathParts(pair[0])
			table, right := pathParts(pair[1])
			if r.parent == "" {
				r.parent = parent
			}
			admCheck(parent == r.parent && table == r.table && !slices.Contains(r.left, left) && !slices.Contains(r.right, right), "ambiguous-join")
			r.left = append(r.left, left)
			r.right = append(r.right, right)
		}
		pending = append(pending, r)
	}
	for len(pending) > 0 {
		i := slices.IndexFunc(pending, func(r relation) bool { _, ok := s.tenants[r.parent]; return ok })
		admCheck(i >= 0, "cyclic-or-missing-relation")
		r := pending[i]
		pending = slices.Delete(pending, i, i+1)
		_, duplicate := s.tenants[r.table]
		admCheck(!duplicate, "ambiguous-join")
		tenant := ""
		if s.tenant != "" {
			n := slices.Index(r.left, s.tenants[r.parent])
			admCheck(n >= 0, "missing-tenant")
			tenant = r.right[n]
		}
		s.tenants[r.table] = tenant
		s.links = append(s.links, r)
		s.tables = append(s.tables, r.table)
	}
	for _, op := range []string{"update", "delete"} {
		rule := apiOps(d, op)
		for _, key := range append(apiStrings(rule["expected"]), apiStrings(rule["expectedOnChange"])...) {
			admCheck(fields[key] != nil, "unknown-precondition")
			if !slices.Contains(s.expected, key) {
				s.expected = append(s.expected, key)
			}
		}
	}
	slices.Sort(s.expected)
	return s
}
func (s *shape) binding(f M, mode string) any {
	step := obj(obj(obj(s.def["execution"])["fields"])[str(f["key"])])
	if value, ok := step[mode]; ok {
		return value
	}
	if mode == "args" {
		return obj(f["calc"])["args"]
	}
	if mode == "write" {
		return f["target"]
	}
	return f["source"]
}
func (s *shape) reference(f M) relation {
	table, col := pathParts(s.binding(f, "read"))
	var found []relation
	for _, r := range s.links {
		if r.parent == table && slices.Contains(r.left, col) && r.target == str(f["mapping"]) && !r.owned {
			found = append(found, r)
		}
	}
	admCheck(len(found) == 1, "ambiguous-reference")
	return found[0]
}
func (s *shape) expressions(field M, col func(string, string) string, driver string) []string {
	if field["mapping"] != nil {
		table, cols := s.root, s.identity
		if field["key"] != "id" {
			r := s.reference(field)
			table, cols = r.table, r.right
		}
		out := []string{}
		for _, k := range cols {
			if k != s.tenants[table] {
				out = append(out, col(table, k))
			}
		}
		admCheck(len(out) > 0, "invalid-reference")
		return out
	}
	calc := obj(field["calc"])
	if calc == nil {
		return []string{col(pathParts(s.binding(field, "read")))}
	}
	args := []string{}
	for _, path := range arr(s.binding(field, "args")) {
		term := col(pathParts(path))
		if v := map[string]string{"empty": "''", "zero": "0"}[str(calc["nulls"])]; v != "" {
			term = "COALESCE(" + term + "," + v + ")"
		}
		args = append(args, term)
	}
	admCheck(len(args) > 0, "invalid-args")
	op := str(calc["op"])
	sign := map[string]string{"add": "+", "subtract": "-", "multiply": "*"}[op]
	if op == "concat" {
		switch driver {
		case "sqlserver":
			sign = "+"
		case "postgresql", "sqlite", "oracle":
			sign = "||"
		default:
			return []string{"CONCAT(" + strings.Join(args, ",") + ")"}
		}
	}
	admCheck(sign != "", "invalid-operation")
	return []string{"(" + strings.Join(args, sign) + ")"}
}
