package main

import (
	"maps"
	"net/url"
	"slices"
	"strings"
)

func planGrants(d, item, rule M, destination string) ([]M, []M) {
	grants, links := []M{}, []M{}
	masks := obj(item["masks"])
	read := apiStrings(apiOps(d, "read")["fields"])
	if len(read) > 0 {
		admCheck(slices.Contains(read, "id"), "fields-denied")
		grants = append(grants, M{"direction": "inbound", "operation": "read", "fields": read, "record_filter": rule, "masks": masks})
	}
	seen := map[string]bool{}
	for _, v := range arr(item["routes"]) {
		r := obj(v)
		dir, op, method, path := str(r["direction"]), str(r["operation"]), str(r["method"]), str(r["path"])
		admCheck(!seen[dir+op] && slices.Contains([]string{"create", "update", "delete"}, op), "invalid-operation")
		seen[dir+op] = true
		paths := obj(r["fields"])
		keys := slices.Sorted(maps.Keys(paths))
		tree, e := apiTree(paths)
		admCheck(e == nil && paths != nil && (len(paths) > 0 || method == "DELETE"), "invalid-fields")
		seg := M{}
		for k, v := range paths {
			seg[k] = strings.Split(str(v), ".")
		}
		if dir == "outbound" {
			base, e := admBase(destination)
			admCheck(e == nil && admPath(path, true) && len(path) <= 1024 && len(base+path) <= 2048, "invalid-path")
			admCheck(method == "POST" || op != "delete" && (method == "PUT" || method == "PATCH") || op == "delete" && method == "DELETE" && strings.Contains(path, "{id}") && len(paths) == 0, "invalid-method")
			admCheck(apiSubset(keys, read) && slices.Contains(read, "id"), "fields-denied")
			if !slices.Contains(keys, "id") {
				keys = append([]string{"id"}, keys...)
			}
		} else {
			admCheck(dir == "inbound" && path == "" && method == "POST" && apiOps(d, op) != nil, "invalid-method")
			admCheck(op == "create" && len(rule) == 0 || op != "create" && paths["id"] != nil, "partner-owner")
			keys = slices.DeleteFunc(keys, func(k string) bool { return k == "id" })
			allowed := apiStrings(apiOps(d, op)["fields"])
			admCheck(apiSubset(keys, allowed) && apiSubset(allowed, keys), "fields-denied")
		}
		for k, v := range obj(r["transforms"]) {
			if x := obj(v)["op"]; x == "mask" || x == "redact" {
				admCheck(dir == "outbound" && jsonText(v) == jsonText(masks[k]), "invalid-mask")
			}
		}
		compiled := M{"tree": tree, "segments": seg, "route": strings.SplitN(path, "{id}", 2)}
		links = append(links, M{"object_key": d["key"], "direction": dir, "operation": op, "method": method, "path": path, "fields": paths, "format": "json", "compiled": compiled, "transforms": r["transforms"]})
		grant := M{"direction": dir, "operation": op, "fields": keys}
		if rule != nil {
			grant["record_filter"] = rule
		}
		grants = append(grants, grant)
	}
	for op := range obj(d["operations"]) {
		admCheck(op == "read" || seen["inbound"+op], "permission")
	}
	admCheck(len(grants) > 0, "permission")
	return grants, links
}
func (a admRequest) report(d, item M, grants, links []M, destination string) ([]M, bool, error) {
	cases := arr(item["scenarios"])
	admCheck(len(cases) > 0 && len(cases) <= 32, "ai-scenarios")
	covered, passed := map[string]bool{}, true
	results := []M{}
	for _, v := range cases {
		sample := obj(v)
		dir, op := str(sample["direction"]), str(sample["operation"])
		admCheck(apiID(sample["title"], 200), "ai-scenarios")
		actual, code, preview, e := a.tryCase(d, sample, grants, links, destination)
		if e != nil {
			if f, ok := e.(*Fault); ok && f.Status < 500 {
				actual, code = "deny", f.Code
			} else {
				return nil, false, e
			}
		}
		if actual == "allow" {
			covered[dir+op] = true
		}
		passed = passed && actual == sample["outcome"]
		results = append(results, M{"actual": actual, "code": code, "title": sample["title"], "outcome": sample["outcome"], "preview": preview})
	}
	for _, g := range grants {
		passed = passed && covered[str(g["direction"])+str(g["operation"])]
	}
	return results, passed, nil
}
func (a admRequest) tryCase(d, sample M, grants, links []M, destination string) (string, string, any, error) {
	dir, op := str(sample["direction"]), str(sample["operation"])
	var grant, route M
	for _, g := range grants {
		if g["direction"] == dir && g["operation"] == op {
			grant = g
		}
	}
	for _, r := range links {
		if r["direction"] == dir && r["operation"] == op {
			route = r
		}
	}
	if grant == nil {
		return "deny", "denied", nil, nil
	}
	b := M{"definition": d, "object_key": d["key"], "grants": grants, "direction": dir, "operation": op}
	data := obj(decode(sample["data"]))
	if data == nil {
		return "deny", "invalid-document", nil, nil
	}
	if dir == "outbound" {
		if !apiSubset(slices.Collect(maps.Keys(data)), apiStrings(grant["fields"])) || data["id"] == nil {
			return "deny", "fields-denied", nil, nil
		}
		b["current"] = maps.Clone(data)
	} else if op == "read" {
		b["fields"] = slices.Collect(maps.Keys(data))
		b["list"] = true
	} else {
		values := M{}
		if e := apiExtract(obj(obj(route["compiled"])["tree"]), data, values); e != nil {
			return "", "", nil, e
		}
		values, e := apiTransform(route, values, d)
		if e != nil {
			return "", "", nil, e
		}
		if op != "create" || values["id"] != nil {
			if !apiID(values["id"], 160) {
				return "deny", "invalid-id", nil, nil
			}
			b["external_id"] = values["id"]
			delete(values, "id")
		}
		b["data"] = values
		b["current"] = obj(decode(sample["current"]))
		b["expected"] = obj(decode(sample["expected"]))
	}
	if r := obj(grant["record_filter"]); r != nil && obj(b["current"]) != nil {
		obj(b["current"])["duaviaOwner"] = r["value"]
	}
	result, e := a.simulate(a.scope, b)
	if e != nil {
		return "", "", nil, e
	}
	if result["status"] == "conflict" {
		return "conflict", str(result["code"]), nil, nil
	}
	if result["status"] != "allowed" {
		return "deny", str(result["code"]), nil, nil
	}
	if dir == "outbound" {
		raw, _, e := apiEncode(route, obj(result["preview"]))
		if e != nil {
			return "", "", nil, e
		}
		address := strings.TrimRight(destination, "/") + strings.ReplaceAll(str(route["path"]), "{id}", url.PathEscape(str(data["id"])))
		return "allow", "ok", M{"method": route["method"], "url": address, "body": decode(raw)}, nil
	}
	return "allow", "ok", result["preview"], nil
}
