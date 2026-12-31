package main

import (
	"slices"
)

func (a admRequest) simulation() (any, error) {
	if a.action == "simulationRun" {
		admCheck(a.body["definition"] == nil && a.body["list"] == nil, "action")
		a.body["form"] = true
		return a.simulate(a.scope, a.body)
	}
	entries, e := rows(a.db, "SELECT object_key,label,definition,draft,status FROM ixl_objects ORDER BY object_key")
	if e != nil {
		return nil, e
	}
	objects := []M{}
	for _, r := range entries {
		for _, version := range []string{"definition", "draft"} {
			d := obj(decode(r[version]))
			if d == nil || version == "draft" && a.scope != "default" {
				continue
			}
			fields := []M{}
			for _, v := range arr(d["fields"]) {
				f := obj(v)
				item := M{}
				for _, k := range []string{"key", "type", "mapping", "internal", "nullable"} {
					if value, ok := f[k]; ok {
						item[k] = value
					}
				}
				fields = append(fields, item)
			}
			objects = append(objects, M{"object_key": r["object_key"], "label": d["label"], "status": r["status"], "version": version, "operations": d["operations"], "fields": fields})
		}
	}
	connections, e := rows(a.db, "SELECT connection_id,connection_key FROM ixl_connections WHERE scope_id=? ORDER BY connection_key", a.scope)
	return M{"objects": objects, "connections": connections}, e
}
func (s *Server) apiPreview(scope, conn string, body M) (M, error) {
	b := M{"connection_id": conn, "version": "definition", "direction": "inbound"}
	for _, k := range []string{"object_key", "operation", "external_id", "data", "expected", "filters", "fields"} {
		b[k] = body[k]
	}
	b["list"] = b["operation"] == "read" && str(b["external_id"]) == ""
	if (b["operation"] == "update" || b["operation"] == "delete") && str(b["external_id"]) == "" {
		return M{"allowed": false, "conflict": false, "code": "invalid-id", "fields": []string{}}, nil
	}
	r, e := s.simulate(scope, b)
	if e != nil {
		return nil, e
	}
	code := str(r["code"])
	if code == "" {
		code = "ok"
	}
	if slices.Contains([]string{"not-found", "partner-owner", "filter-denied"}, code) {
		code = "denied"
	}
	return M{"allowed": r["status"] == "allowed", "conflict": r["status"] == "conflict", "code": code, "fields": apiStrings(r["fields"])}, nil
}

type scenario struct {
	*Server
	scope, conn, key, op, dir                                 string
	body, def, rule, readRule, masks, current, data, expected M
	allowed, read, steps                                      []string
}

func (s *Server) simulate(scope string, b M) (result M, err error) {
	c := &scenario{Server: s, scope: scope, conn: str(b["connection_id"]), key: str(b["object_key"]), op: str(b["operation"]), dir: str(b["direction"]), body: b, steps: []string{"object"}}
	defer func() {
		if v := recover(); v != nil {
			if f, ok := v.(*Fault); ok {
				err = f
			} else {
				panic(v)
			}
		}
		if f, ok := err.(*Fault); ok && f.Status < 500 {
			status := "invalid"
			if f.Status == 409 {
				status = "conflict"
			} else if f.Status == 403 || f.Status == 404 {
				status = "denied"
			}
			result = M{"status": status, "code": f.Code, "steps": c.steps}
			err = nil
		}
	}()
	if err = c.selectGrants(); err != nil {
		return nil, err
	}
	return c.preview()
}
func (c *scenario) grant(dir, op string) (M, error) {
	if c.body["grants"] != nil {
		for _, v := range arr(c.body["grants"]) {
			g := obj(v)
			if g["direction"] == dir && g["operation"] == op {
				if e := admValidRuleIfSet(g, c.def); e != nil {
					return nil, e
				}
				return g, nil
			}
		}
		return nil, nil
	}
	g, e := apiRule(c.SQL, c.scope, c.conn, c.key, dir, op)
	if g == nil || e != nil {
		return nil, e
	}
	for _, k := range []string{"fields", "record_filter", "masks"} {
		g[k] = decode(g[k])
	}
	return g, nil
}
func admValidRuleIfSet(g, d M) error {
	if g["record_filter"] != nil {
		return admValidRule(obj(g["record_filter"]), apiFields(d), 0)
	}
	return nil
}
func (c *scenario) selectGrants() error {
	b := c.body
	c.def = obj(b["definition"])
	if c.def == nil {
		version := str(b["version"])
		admCheck(version == "definition" || version == "draft" && c.scope == "default", "permission")
		r, e := one(c.SQL, "SELECT definition,draft,status FROM ixl_objects WHERE object_key=?", c.key)
		if e != nil {
			return e
		}
		c.def = obj(decode(r[version]))
		if c.def == nil {
			return fault(404, "not-found")
		}
		if version == "definition" && r["status"] != "active" && b["grants"] == nil {
			return fault(403, "operation-denied")
		}
	}
	c.steps = append(c.steps, "permissions")
	admCheck(c.dir == "outbound" || c.dir == "inbound", "operation")
	admCheck(slices.Contains([]string{"create", "update", "delete"}, c.op) || c.op == "read" && c.dir == "inbound", "operation")
	read, e := c.grant("inbound", "read")
	if e != nil {
		return e
	}
	c.readRule = obj(read["record_filter"])
	c.masks = obj(read["masks"])
	c.read = apiIntersection(apiStrings(apiOps(c.def, "read")["fields"]), apiStrings(read["fields"]))
	grant, e := c.grant(c.dir, c.op)
	if e != nil {
		return e
	}
	if grant == nil {
		return fault(403, "denied")
	}
	c.rule = obj(grant["record_filter"])
	c.allowed = apiStrings(grant["fields"])
	if c.dir == "outbound" || c.op == "read" {
		if !apiOwner(c.def, c.readRule) {
			return fault(403, "partner-owner")
		}
		c.allowed = apiIntersection(c.read, c.allowed)
		if len(c.allowed) == 0 || c.dir == "outbound" && !slices.Contains(c.allowed, "id") {
			return fault(403, "fields-denied")
		}
		if b["fields"] != nil {
			requested := apiStrings(b["fields"])
			if len(requested) == 0 || !apiSubset(requested, c.allowed) {
				return fault(403, "fields-denied")
			}
			c.allowed = requested
		}
	} else {
		c.allowed = apiIntersection(c.allowed, apiStrings(apiOps(c.def, c.op)["fields"]))
	}
	return nil
}
