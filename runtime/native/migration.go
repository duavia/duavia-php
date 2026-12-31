package main

import (
	"database/sql"
	"maps"
	"slices"
	"strings"
)

type objectPlan struct {
	*shape
	migration        admMigration
	desired, preview M
	schema           []M
}

func (s *Server) discover(db DB) (M, error) {
	if cfg := obj(s.Config["source"]); cfg != nil {
		return s.sourceCatalog(cfg, false)
	}
	return s.catalog(db)
}
func (s *Server) planObject(db DB, catalog, def M) (*objectPlan, error) {
	sh := shapeOf(def)
	old, e := one(db, "SELECT definition FROM ixl_objects WHERE object_key=?", sh.key)
	if e != nil {
		return nil, e
	}
	source := obj(s.Config["source"])
	p := &objectPlan{shape: sh, migration: admMigration{server: s, install: db}}
	p.schema = sh.validate(catalog, obj(decode(old["definition"])), source)
	p.desired = sh.statements(source != nil)
	if yes(s.Config["legacyMysql"]) {
		p.desired=M{}
	}
	prior, e := rows(db, "SELECT object_name,desired_ddl,installed_ddl,status FROM ixl_ddl_steps WHERE object_key=? ORDER BY started_at,step_no", sh.key)
	if e != nil {
		return nil, e
	}
	journal := map[string]M{}
	names := maps.Clone(p.desired)
	for _, r := range prior {
		name := str(r["object_name"])
		journal[name] = r
		names[name] = true
	}
	for _, name := range slices.Sorted(maps.Keys(names)) {
		step := admStep{name: name, kind: "VIEW", object: sh.key, ddl: str(p.desired[name])}
		if strings.HasPrefix(name, "ixl_cap_"+sh.key+"_") {
			step.kind = "TRIGGER"
		} else if name != "ixl_src_"+sh.key && name != "ixl_evt_"+sh.key {
			return nil, fault(409, "unmanaged-object")
		}
		step.statement = step.ddl
		current, e := admObserved(db, step)
		if e != nil {
			return nil, e
		}
		if current != nil {
			state := journal[name]
			if state == nil || current != state["installed_ddl"] {
				return nil, fault(409, "definition-changed-"+name)
			}
			if state["status"] == "applied" && state["desired_ddl"] == step.ddl {
				continue
			}
			step.prior = state["desired_ddl"]
			if step.kind == "TRIGGER" || step.ddl == "" {
				drop := step
				drop.ddl = "DROP " + step.kind + " " + quoted(name)
				drop.statement = drop.ddl
				p.migration.steps = append(p.migration.steps, drop)
			}
		}
		if step.ddl != "" {
			p.migration.steps = append(p.migration.steps, step)
		}
	}
	cost := []M{}
	if source == nil {
		for _, r := range sh.links {
			fields, conditions := []string{}, []string{}
			for _, k := range r.left {
				fields = append(fields, quoted(k))
				conditions = append(conditions, quoted(k)+" IS NOT NULL")
			}
			item, e := one(db, "SELECT COUNT(*) AS fanout FROM "+quoted(r.parent)+" WHERE "+strings.Join(conditions, " AND ")+" GROUP BY "+strings.Join(fields, ",")+" ORDER BY fanout DESC LIMIT 1")
			if e != nil {
				return nil, e
			}
			cost = append(cost, M{"source": r.table, "fanout": num(item["fanout"])})
		}
	}
	p.preview = M{"ddl": p.migration.plan()["ddl"], "cost": cost, "contract": def, "dependencies": sh.tables}
	return p, nil
}
func (p *objectPlan) prepare(partner bool) error {
	db := p.migration.install
	if partner {
		_, e := db.Exec("INSERT INTO ixl_objects(object_key,status) VALUES(?,'paused') ON DUPLICATE KEY UPDATE object_key=object_key", p.key)
		if e != nil {
			return e
		}
	} else if e := exec(db, "UPDATE ixl_objects SET status='paused' WHERE object_key=?", p.key); e != nil {
		return e
	}
	plan := uuid()
	for i, step := range p.migration.steps {
		if e := p.migration.applyStep(step, plan, i+1); e != nil {
			exec(db, "UPDATE ixl_ddl_steps SET status='failed',finished_at=UTC_TIMESTAMP(6),error_code='ddl-failed' WHERE plan_id=? AND step_no=?", plan, i+1)
			return fault(409, "ddl-failed-"+step.name)
		}
	}
	return nil
}
func (p *objectPlan) activate(tx *sql.Tx, partner bool) error {
	s := p.migration.server
	if source := obj(s.Config["source"]); source != nil {
		db, e := s.source(source)
		if e != nil {
			return e
		}
		defer db.Close()
		if e = exec(tx, "DELETE FROM ixl_source_rows WHERE object_key=?", p.key); e != nil {
			return e
		}
		if e = s.sourceRecords(db, p.def, func(scope string, row M) error {
			return exec(tx, "INSERT INTO ixl_source_rows(object_key,scope_id,local_key,data) VALUES(?,?,?,?)", p.key, scope, row["id"], jsonText(row))
		}); e != nil {
			return e
		}
	}
	if e := exec(tx, "DELETE FROM ixl_dependencies WHERE object_key=?", p.key); e != nil {
		return e
	}
	for _, name := range p.tables {
		if e := exec(tx, "INSERT INTO ixl_dependencies(object_key,path_key,source_table) VALUES(?,?,?)", p.key, name, name); e != nil {
			return e
		}
	}
	guard := ""
	if partner {
		guard = " AND draft IS NULL AND definition IS NULL AND status='paused'"
	}
	return admAffected(tx, "UPDATE ixl_objects SET label=?,definition=?,plan=?,draft=NULL,status='active' WHERE object_key=?"+guard, p.def["label"], jsonText(p.def), jsonText(p.desired), p.key)
}
