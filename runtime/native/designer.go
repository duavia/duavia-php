package main

import (
	"database/sql"
	"strings"
)

func (s *Server) designer(actor M, action string, body M) (result any, err error) {
	a := admRequest{Server: s, db: s.SQL, actor: actor, action: action, body: body, scope: str(actor["scope"]), user: str(actor["admin"])}
	if a.user == "" || a.scope == "" {
		return nil, fault(403, "permission")
	}
	switch action {
	case "impactOptions", "impactRun":
		a.require("Admin", true)
		return a.impact()
	case "simulationOptions", "simulationRun":
		a.require("Admin", false)
		return a.simulation()
	}
	s.editor.Lock()
	defer s.editor.Unlock()
	defer func() {
		if v := recover(); v != nil {
			if f, ok := v.(*Fault); ok {
				err = f
			} else {
				panic(v)
			}
		}
		state := "ok"
		if err != nil {
			state = "denied"
		}
		if auditErr := a.audit(state, token(), nil); err == nil {
			err = auditErr
		}
		s.publish(a.scope)
	}()
	key := str(body["object_key"])
	if action == "objectState" {
		a.require("Operator", true)
		latest, e := one(s.SQL, "SELECT status FROM ixl_ddl_steps WHERE object_key=? ORDER BY started_at DESC,step_no DESC LIMIT 1", key)
		if e != nil {
			return nil, e
		}
		if latest != nil && latest["status"] != "applied" {
			return nil, fault(409, "incomplete-ddl")
		}
		status := "paused"
		if yes(body["active"]) {
			status = "active"
		}
		return M{}, admAffected(s.SQL, "UPDATE ixl_objects SET status=? WHERE object_key=? AND definition IS NOT NULL AND status IN ('paused','active')", status, key)
	}
	a.require("Admin", true)
	if action == "aiSettings" || action == "aiSuggest" {
		return a.provider()
	}
	login := admCredentials(body)
	db, e := s.connect(s.Config, login)
	if e != nil {
		return nil, fault(422, "migration-credential-required")
	}
	defer db.Close()
	catalog, e := s.discover(db)
	if e != nil {
		return nil, e
	}
	if action == "refreshSchema" {
		return catalog, s.save("metadata", s.seal(jsonText(catalog)))
	}
	if strings.HasPrefix(action, "integration") || strings.HasPrefix(action, "partner") {
		return a.provision(db, catalog)
	}
	admCheck(syntaxKey.MatchString(key), "object-key")
	item, e := one(db, "SELECT draft FROM ixl_objects WHERE object_key=? AND draft IS NOT NULL", key)
	if e != nil {
		return nil, e
	}
	if item == nil {
		return nil, fault(409, "draft")
	}
	def := obj(body["compiledObject"])
	if def["key"] != key || !equalContract(def, obj(decode(item["draft"]))) {
		return nil, fault(409, "planChanged")
	}
	p, e := s.planObject(db, catalog, def)
	if e != nil {
		return nil, e
	}
	name := "review-" + key
	binding := jsonText(M{"preview": p.preview, "admin": a.user, "schema": p.schema})
	if action == "plan" {
		return p.preview, s.save(name, s.seal(binding))
	}
	if !s.exists(name) || body["confirmed"] != true {
		return nil, fault(409, "review-required")
	}
	checked, e := s.open(s.read(name))
	if e != nil || checked != binding || jsonText(body["plan"]) != jsonText(p.preview) {
		return nil, fault(409, "planChanged")
	}
	if e = p.prepare(false); e != nil {
		return nil, e
	}
	if e = transaction(db, func(tx *sql.Tx) error { return p.activate(tx, false) }); e != nil {
		return nil, e
	}
	return M{}, s.remove(name)
}
