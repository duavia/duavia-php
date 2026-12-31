package main

import (
	"context"
	"database/sql"
	"time"
)

func (s *Server) adminMigrate(action string, body M, ready bool) (any, error) {
	cfg, login := s.Config, body
	if !ready {
		cfg, login = admConfig(body), obj(body["install"])
	} else if !yes(s.health()["exclusive"]) {
		return nil, fault(409, "not-exclusive")
	}
	pool, err := s.connect(cfg, admCredentials(login))
	if err != nil {
		return nil, err
	}
	defer pool.Close()
	conn, err := pool.Conn(context.Background())
	if err != nil {
		return nil, err
	}
	defer conn.Close()
	db := admPinned{conn}
	lock := "duavia." + str(cfg["database"])
	if !ready {
		result, err := one(db, "SELECT GET_LOCK(?,0) AS acquired", lock)
		if err != nil {
			return nil, err
		}
		if num(result["acquired"]) != 1 {
			return nil, fault(409, "not-exclusive")
		}
	}
	accounts := map[string]*sql.DB{}
	for _, role := range []string{"runtime", "dml", "cdc"} {
		login, err := s.connect(cfg, obj(cfg[role]))
		if err != nil {
			return nil, err
		}
		defer login.Close()
		accounts[role] = login
	}
	server, err := admPreflight(db, accounts, cfg)
	if err != nil {
		return nil, err
	}
	migration := admMigration{server: s, install: db, remove: action == "uninstall",
		source: M{"database": cfg["database"], "uuid": server["source_uuid"]}}
	if err = migration.inspect(); err != nil {
		return nil, err
	}
	if migration.remove {
		if err = s.adminControl("pause"); err != nil {
			return nil, err
		}
		if err = migration.run(); err != nil {
			return nil, err
		}
		return M{"status": "uninstalled"}, nil
	}
	plan := migration.plan()
	source := obj(cfg["source"])
	var metadata M
	if source != nil {
		metadata, err = s.sourceCatalog(source, false)
		if err != nil {
			return nil, err
		}
		names := []string{}
		for _, record := range arr(decode(jsonText(metadata["tables"]))) {
			names = append(names, str(obj(record)["name"]))
		}
		plan["source"] = M{"driver": source["driver"], "tables": names}
		if ddl := str(metadata["ddl"]); ddl != "" {
			plan["ddl"] = append(plan["ddl"].([]string), ddl)
			obj(plan["source"])["ddl"] = ddl
		}
	}
	if action == "doctor" {
		return M{"server": server, "pending": len(plan["ddl"].([]string))}, nil
	}
	if action == "plan" {
		admRemember(body, plan)
		return plan, nil
	}
	if time.Now().After(admPreview.expires) || admPreview.check != jsonText([]M{body, plan}) {
		return nil, fault(409, "plan-changed")
	}
	if ready && len(plan["ddl"].([]string)) > 0 && !s.exists("paused") {
		return nil, fault(409, "pause-required")
	}
	admPreview.body = nil
	admPreview.check = ""
	if err = migration.run(); err != nil {
		return nil, err
	}
	if source != nil {
		if str(metadata["ddl"]) != "" {
			metadata, err = s.sourceCatalog(source, true)
			if err == nil {
				err = s.save("source-installed", "1")
			}
		}
		delete(metadata, "ddl")
	} else {
		metadata, err = s.catalog(db)
	}
	if err != nil {
		return nil, err
	}
	if err = exec(db, `INSERT INTO ixl_scopes(scope_id,scope_key) VALUES('default','default')
        ON DUPLICATE KEY UPDATE scope_key=scope_key`); err != nil {
		return nil, err
	}
	if err = admAccess(accounts["runtime"], accounts["dml"], source != nil); err != nil {
		return nil, err
	}
	if err = s.save("metadata", s.seal(jsonText(metadata))); err != nil {
		return nil, err
	}
	if ready {
		return M{"configured": true}, nil
	}
	if _, err = one(db, "SELECT RELEASE_LOCK(?) AS released", lock); err != nil {
		return nil, err
	}
	return s.adminInitialize(cfg, body)
}
