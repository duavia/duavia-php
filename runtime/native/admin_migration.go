package main

import (
	"slices"
	"strings"
)

func (m *admMigration) compare(step admStep, state, pending M) error {
	key := step.name
	if step.prior == nil {
		if m.remove {
			return nil
		}
		if state["status"] == "applied" && step.kind == "TABLE" {
			return fault(409, "restore-required-"+key)
		}
	} else if state["status"] == "applied" {
		if state["installed_ddl"] != step.prior {
			return fault(409, "definition-changed-"+key)
		}
		if state["desired_ddl"] != step.ddl {
			if key != "ixl_permissions" || m.remove ||
				state["desired_ddl"] != strings.Replace(step.ddl, "record_filter JSON,masks JSON,", "record_filter JSON,", 1) {
				return fault(409, "definition-changed-"+key)
			}
			step.statement = admMaskAlter
		} else if !m.remove {
			return nil
		}
	} else if pending["database"] == m.source["database"] && pending["uuid"] == m.source["uuid"] &&
		pending["key"] == key && pending["ddl"] == step.ddl {
		if key == "ixl_permissions" && state["previous_ddl"] == step.prior {
			step.statement = admMaskAlter
		} else {
			if err := m.verify(step, step.prior); err != nil {
				return err
			}
			step.recovered = true
		}
	} else {
		return fault(409, "unmanaged-object-"+key)
	}
	if m.remove {
		step.ddl = "DROP TRIGGER " + admQuote + key + admQuote
		step.statement = step.ddl
		step.recovered = false
	}
	m.steps = append(m.steps, step)
	return nil
}

func (m *admMigration) removeObjects() error {
	journal, err := rows(m.install, `SELECT object_name,object_key,status,installed_ddl FROM ixl_ddl_steps
        WHERE object_key IS NOT NULL ORDER BY started_at,step_no`)
	if err != nil {
		return err
	}
	latest := map[string]M{}
	for _, row := range journal {
		latest[str(row["object_name"])] = row
	}
	names := []string{}
	for name := range latest {
		names = append(names, name)
	}
	slices.Sort(names)
	for _, name := range names {
		row := latest[name]
		key := str(row["object_key"])
		admCheck(admMatches("ixl_[a-zA-Z0-9_]{1,60}", name), "invalid-name")
		kind := "VIEW"
		if strings.HasPrefix(name, "ixl_cap_"+key+"_") {
			kind = "TRIGGER"
		} else if name != "ixl_evt_"+key && name != "ixl_src_"+key {
			return fault(409, "unmanaged-object-"+name)
		}
		ddl := "DROP " + kind + " " + admQuote + name + admQuote
		step := admStep{name: name, kind: kind, object: key, ddl: ddl, statement: ddl}
		step.prior, err = admObserved(m.install, step)
		if err != nil {
			return err
		}
		if step.prior == nil {
			continue
		}
		if row["status"] != "applied" || row["installed_ddl"] != step.prior {
			return fault(409, "definition-changed-"+name)
		}
		m.steps = append(m.steps, step)
	}
	return nil
}

func (m *admMigration) plan() M {
	ddl, recovered := []string{}, []string{}
	for _, step := range m.steps {
		if step.recovered {
			recovered = append(recovered, step.name)
		} else {
			ddl = append(ddl, step.statement)
		}
	}
	return M{"database": m.source["database"], "uuid": m.source["uuid"], "ddl": ddl, "recovered": recovered}
}

func (m *admMigration) applyStep(step admStep, id string, seq int) error {
	begin := func() error {
		return exec(m.install, `INSERT INTO ixl_ddl_steps(plan_id,step_no,object_key,object_name,previous_ddl,desired_ddl,status,started_at)
           VALUES(?,?,NULLIF(?,''),?,?,?,'running',UTC_TIMESTAMP(6))`, id, seq, step.object, step.name, step.prior, step.ddl)
	}
	if step.name != admJournal {
		if err := begin(); err != nil {
			return err
		}
	}
	if !step.recovered {
		if err := exec(m.install, step.statement); err != nil {
			return err
		}
	}
	if step.name == admJournal {
		if err := begin(); err != nil {
			return err
		}
	}
	observed, err := admObserved(m.install, step)
	if err != nil {
		return err
	}
	if err = m.verify(step, observed); err != nil {
		return err
	}
	status := "applied"
	if m.remove {
		status = "removed"
	}
	return exec(m.install, `UPDATE ixl_ddl_steps SET status=?,installed_ddl=?,finished_at=UTC_TIMESTAMP(6)
        WHERE plan_id=? AND step_no=?`, status, observed, id, seq)
}

func (m *admMigration) run() error {
	id := uuid()
	if err := m.server.save("install-source", m.server.seal(jsonText(m.source))); err != nil {
		return err
	}
	for i, step := range m.steps {
		pending := M{"database": m.source["database"], "uuid": m.source["uuid"], "key": step.name, "ddl": step.ddl}
		if err := m.server.save("install-step", m.server.seal(jsonText(pending))); err != nil {
			return err
		}
		if err := m.applyStep(step, id, i+1); err != nil {
			if step.name != admJournal {
				_ = exec(m.install, `UPDATE ixl_ddl_steps SET status='failed',finished_at=UTC_TIMESTAMP(6),error_code='ddl-failed'
                    WHERE plan_id=? AND step_no=?`, id, i+1)
			}
			return fault(409, "ddl-failed-"+step.name)
		}
		if err := m.server.remove("install-step"); err != nil {
			return err
		}
	}
	return nil
}
