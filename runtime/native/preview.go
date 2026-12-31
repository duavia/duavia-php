package main

import (
	"maps"
	"slices"
)

func (c *scenario) resolve() error {
	b := c.body
	external := str(b["external_id"])
	var e error
	c.data, e = c.values("data")
	if e != nil {
		return e
	}
	c.expected, e = c.values("expected")
	if e != nil {
		return e
	}
	if external == "" || b["grants"] != nil {
		c.current, e = c.values("current")
		if e == nil && external != "" {
			c.current["id"] = external
		}
		return e
	}
	if !apiID(external, 160) || b["version"] != "definition" {
		return fault(422, "identity")
	}
	if c.op == "create" && c.dir == "inbound" {
		r, e := one(c.SQL, "SELECT status FROM ixl_identity_map WHERE scope_id=? AND connection_id=? AND object_key=? AND external_id=?", c.scope, c.conn, c.key, external)
		if e != nil {
			return e
		}
		if r != nil {
			return fault(409, "identity-conflict")
		}
		c.current = M{}
		return nil
	}
	local, e := apiLocal(c.SQL, c.scope, c.conn, c.key, external, false)
	if e != nil {
		return e
	}
	c.current, e = apiRecord(c.SQL, c.scope, c.key, local, false)
	if e != nil {
		return e
	}
	c.current["id"] = external
	for name, f := range apiFields(c.def) {
		_, write := c.data[name]
		_, expected := c.expected[name]
		if name == "id" || f["mapping"] == nil || c.current[name] == nil || !write && !expected {
			continue
		}
		r, e := one(c.SQL, "SELECT external_id FROM ixl_identity_map WHERE scope_id=? AND connection_id=? AND object_key=? AND local_key=? AND status='active'", c.scope, c.conn, f["mapping"], c.current[name])
		if e != nil {
			return e
		}
		if r == nil {
			return fault(409, "identity-unresolved")
		}
		c.current[name] = r["external_id"]
	}
	return nil
}
func (c *scenario) preview() (M, error) {
	c.steps = append(c.steps, "identity")
	if e := c.resolve(); e != nil {
		return nil, e
	}
	c.steps = append(c.steps, "fields", "record_filter")
	current := c.current
	target := c.dir == "outbound"
	var mapping M
	if target || c.op == "read" {
		if len(c.data) > 0 || len(c.expected) > 0 {
			return nil, fault(422, "invalid-document")
		}
		rule := obj(c.body["filters"])
		if c.body["filters"] != nil {
			var e error
			rule, e = apiFilter(c.SQL, c.scope, c.conn, apiFields(c.def), c.read, c.body["filters"], 0)
			if e != nil {
				return nil, e
			}
		}
		if !yes(c.body["list"]) {
			for _, test := range []M{rule, c.rule, c.readRule} {
				if len(test) > 0 && !apiEvaluate(test, current) {
					return nil, fault(403, "filter-denied")
				}
			}
		}
		if target && c.body["grants"] == nil {
			c.steps = append(c.steps, "destination")
			r, e := one(c.SQL, "SELECT destination,topic_arn,queue_url FROM ixl_connections WHERE scope_id=? AND connection_id=?", c.scope, c.conn)
			if e != nil {
				return nil, e
			}
			if str(r["destination"])+str(r["topic_arn"])+str(r["queue_url"]) == "" {
				return nil, fault(422, "destination")
			}
			mapping, e = apiMapping(c.SQL, c.scope, c.conn, c.key, c.dir, c.op)
			if e != nil {
				return nil, e
			}
			if mapping != nil {
				keys := slices.Sorted(maps.Keys(obj(mapping["fields"])))
				if !apiSubset(keys, c.allowed) {
					return nil, fault(403, "fields-denied")
				}
				c.allowed = keys
			}
		}
	} else {
		if e := apiWriteCheck(c.def, c.op, c.data, c.expected, c.allowed, c.read); e != nil {
			return nil, e
		}
		if c.op != "create" {
			if len(c.rule) > 0 && !apiEvaluate(c.rule, current) {
				return nil, fault(403, "filter-denied")
			}
			c.steps = append(c.steps, "expected")
			for k, v := range c.expected {
				if value, ok := current[k]; !ok || jsonText(value) != jsonText(v) {
					return nil, fault(409, "conflict")
				}
			}
			for _, k := range apiStrings(apiOps(c.def, c.op)["expectedOnChange"]) {
				if v, ok := c.data[k]; ok && jsonText(v) != jsonText(current[k]) {
					if _, present := c.expected[k]; !present {
						return nil, fault(409, "missing-expected")
					}
				}
			}
		}
		if c.op != "delete" {
			c.steps = append(c.steps, "after")
			merged := maps.Clone(current)
			maps.Copy(merged, c.data)
			if len(c.rule) > 0 && !apiEvaluate(c.rule, merged) {
				return nil, fault(403, "filter-denied")
			}
		}
		current = c.data
		c.allowed = slices.Sorted(maps.Keys(current))
	}
	fields, preview := []string{}, M{}
	for _, v := range arr(c.def["fields"]) {
		f := obj(v)
		key := str(f["key"])
		if !yes(f["internal"]) && slices.Contains(c.allowed, key) {
			fields = append(fields, key)
			if value, ok := current[key]; ok && (str(c.body["external_id"]) == "" || c.body["grants"] != nil) {
				preview[key] = value
			}
		}
	}
	if target || c.op == "read" {
		preview = apiApplyMasks(c.masks, preview)
	}
	if mapping != nil && len(preview) > 0 {
		var e error
		preview, e = apiTransform(mapping, preview, c.def)
		if e != nil {
			return nil, e
		}
	}
	return M{"status": "allowed", "fields": fields, "preview": preview, "steps": c.steps}, nil
}
