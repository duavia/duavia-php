package main

import (
	"database/sql"
	"maps"
	"strings"
	"time"
)

func (a admRequest) provision(db *sql.DB, catalog M) (M, error) {
	b := a.body
	single := strings.HasPrefix(a.action, "partner")
	endpoint := str(a.Config["apiOrigin"])
	name := "review-integration-" + digest(a.user)
	if single {
		key := str(b["object_key"])
		admCheck(syntaxKey.MatchString(key), "object-key")
		name = "review-partner-" + key
		endpoint += "/api/objects/" + key
	}
	activate := strings.HasSuffix(a.action, "Apply")
	var saved M
	if activate {
		if !a.exists(name) || b["confirmed"] != true {
			return nil, fault(409, "review-required")
		}
		raw, e := a.open(a.read(name))
		if e != nil {
			return nil, e
		}
		saved = obj(decode(raw))
		if saved["ticket"] != b["ticket"] || saved["admin"] != a.user || saved["login"] != b["user"] || saved["endpoint"] != endpoint || int64(num(saved["expires"])) <= time.Now().Unix() {
			return nil, fault(409, "partner-expired")
		}
		b = obj(saved["request"])
	}
	partner := str(b["partner"])
	admCheck(apiID(partner, 96) && partner == strings.TrimSpace(partner), "partner-invalid")
	existing, e := one(a.db, "SELECT connection_id FROM ixl_connections WHERE scope_id=? AND connection_key=?", a.scope, partner)
	if e != nil {
		return nil, e
	}
	if existing != nil {
		return nil, fault(409, "partner-exists")
	}
	items := arr(b["objects"])
	if single {
		items = []any{M{"definition": b["compiledObject"], "ownership": b["ownership"]}}
	}
	admCheck(len(items) > 0 && len(items) <= 8, "ai-selection")
	report := M{"partner": partner, "endpoint": endpoint, "destination": b["destination"]}
	reports, objects := []M{}, []M{}
	plans := []*objectPlan{}
	keys := map[string]bool{}
	valid, outbound := true, false
	for _, v := range items {
		item := obj(v)
		def := obj(item["definition"])
		sh := shapeOf(def)
		admCheck(!keys[sh.key] && sh.tenant == "" && len(sh.tables) <= 8, "ai-selection")
		keys[sh.key] = true
		prior, e := one(db, "SELECT status,draft,definition FROM ixl_objects WHERE object_key=?", sh.key)
		if e != nil {
			return nil, e
		}
		if prior != nil && (prior["status"] != "paused" || prior["draft"] != nil || prior["definition"] != nil) {
			return nil, fault(409, "partner-changed")
		}
		spec := obj(item["ownership"])
		if single {
			admCheck(sh.key == b["object_key"] && len(obj(def["operations"])) == 1 && !yes(def["writesConfirmed"]) && len(apiStrings(apiOps(def, "read")["fields"])) > 1, "partner-read-only")
			for _, f := range sh.fields {
				admCheck(yes(f["readOnly"]) && f["target"] == nil && f["calc"] == nil, "partner-read-only")
			}
		} else {
			admCheck(spec["mode"] == b["access"], "partner-owner")
		}
		p, e := a.planObject(db, catalog, def)
		if e != nil {
			return nil, e
		}
		rule, e := a.ownership(db, catalog, p, spec, partner)
		if e != nil {
			return nil, e
		}
		grants, links := planGrants(def, item, rule, str(b["destination"]))
		for _, route := range links {
			outbound = outbound || route["direction"] == "outbound"
		}
		plans = append(plans, p)
		objects = append(objects, M{"key": sh.key, "grants": grants, "links": links, "schema": p.schema, "ddl": p.preview["ddl"]})
		preview := maps.Clone(p.preview)
		delete(preview, "contract")
		preview["object_key"] = sh.key
		if single {
			maps.Copy(report, preview)
			report["fields"] = grants[0]["fields"]
			report["ownership"] = maps.Clone(spec)
			if rule != nil {
				obj(report["ownership"])["value"] = str(rule["value"])
			}
		} else if !activate {
			results, passed, e := a.report(def, item, grants, links, str(b["destination"]))
			if e != nil {
				return nil, e
			}
			valid = valid && passed
			preview["passed"] = passed
			preview["results"] = results
			preview["grants"] = grants
			reports = append(reports, preview)
		}
	}
	admCheck(outbound == (str(b["destination"]) != ""), "invalid-endpoint")
	if activate {
		if jsonText(objects) != jsonText(saved["objects"]) {
			return nil, fault(409, "partner-changed")
		}
		if e = a.remove(name); e != nil {
			return nil, e
		}
		return a.activatePartner(db, plans, objects, partner, endpoint, str(b["destination"]), single)
	}
	if !single {
		report["objects"] = reports
	}
	if !valid {
		return report, nil
	}
	ticket := token()
	report["ticket"] = ticket
	input := maps.Clone(b)
	delete(input, "user")
	delete(input, "password")
	review := M{"ticket": ticket, "admin": a.user, "login": a.body["user"], "endpoint": endpoint, "expires": time.Now().Unix() + 600, "request": input, "objects": objects}
	return report, a.Server.save(name, a.seal(jsonText(review)))
}
