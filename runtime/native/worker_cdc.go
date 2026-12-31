package main

import (
	"context"
	"database/sql"
	"encoding/hex"
	"maps"
	"regexp"
	"slices"
)

var workerPGName = regexp.MustCompile("^[a-z_][a-z0-9_]{0,62}$")

func (s *Server) cdcPrepare(cfg, body M, tables []string) (M, string, error) {
	db, err := s.source(cfg)
	if err != nil {
		return nil, "", err
	}
	defer db.Close()
	switch cfg["driver"] {
	case "postgresql":
		slot, publication := str(body["slot"]), str(body["publication"])
		if !workerPGName.MatchString(slot) || !workerPGName.MatchString(publication) {
			return nil, "", fault(422, "cdc-name")
		}
		start, err := one(db, `SELECT confirmed_flush_lsn::text AS pos,current_schema() AS ns
   FROM pg_replication_slots WHERE slot_name=$1 AND plugin='pgoutput' AND database=current_database()
   AND NOT active AND NOT temporary`, slot)
		if err != nil {
			return nil, "", err
		}
		if str(start["pos"]) == "" {
			return nil, "", fault(422, "cdc-slot")
		}
		items, err := rows(db, `SELECT t.tablename AS tbl,to_jsonb(t)->>'rowfilter' AS rule
   FROM pg_publication_tables t JOIN pg_publication p ON p.pubname=t.pubname
   WHERE p.pubname=$1 AND t.schemaname=current_schema() AND p.pubinsert AND p.pubupdate
   AND p.pubdelete AND p.pubtruncate`, publication)
		if err != nil {
			return nil, "", err
		}
		covered := []string{}
		for _, table := range items {
			if str(table["rule"]) == "" {
				covered = append(covered, str(table["tbl"]))
			}
		}
		if len(covered) == 0 || !apiSubset(tables, covered) {
			return nil, "", fault(422, "cdc-coverage")
		}
		slices.Sort(covered)
		return M{"slot": slot, "publication": publication, "schema": start["ns"], "tables": covered}, str(start["pos"]), nil
	case "sqlserver":
		data, err := rows(db, `SELECT OBJECT_NAME(source_object_id) AS tbl,capture_instance AS instance
   FROM cdc.change_tables WHERE OBJECT_SCHEMA_NAME(source_object_id)=SCHEMA_NAME()
   AND start_lsn IS NOT NULL AND (has_drop_pending=0 OR has_drop_pending IS NULL)
   ORDER BY start_lsn,capture_instance`)
		if err != nil {
			return nil, "", err
		}
		instances := M{}
		for _, row := range data {
			instances[str(row["tbl"])] = row["instance"]
		}
		if len(instances) == 0 || !apiSubset(tables, slices.Collect(maps.Keys(instances))) {
			return nil, "", fault(422, "cdc-coverage")
		}
		pos, err := workerMaxLSN(db)
		if err != nil {
			return nil, "", err
		}
		return M{"instances": instances}, hex.EncodeToString(pos), nil
	case "oracle":
		pos, err := workerMaxSCN(db)
		if err != nil {
			return nil, "", err
		}
		for _, table := range tables {
			q := "SELECT VERSIONS_STARTSCN FROM " + sourceQuote("oracle", table) + " VERSIONS BETWEEN SCN :1 AND :2 WHERE ROWNUM=1"
			if _, err = rows(db, q, pos, pos); err != nil {
				return nil, "", err
			}
		}
		return M{}, str(pos), nil
	}
	return nil, "", fault(422, "cdc-source")
}

type workerPair struct{ scope, local string }

type workerChanges struct {
	targets map[string][]*shape
	columns map[string][]string
	keys    map[string]map[workerPair]bool
	refresh map[string]bool
}

func workerTrack(models []*shape) *workerChanges {
	changes := &workerChanges{map[string][]*shape{}, map[string][]string{}, map[string]map[workerPair]bool{}, map[string]bool{}}
	for _, model := range models {
		for _, table := range model.tables {
			changes.targets[table] = append(changes.targets[table], model)
		}
		cols := append(changes.columns[model.root], apiStrings(obj(model.def["identity"])["localKey"])...)
		slices.Sort(cols)
		changes.columns[model.root] = slices.Compact(cols)
	}
	return changes
}

func (c *workerChanges) record(table string, row M) {
	for _, model := range c.targets[table] {
		key := model.key
		if c.refresh[key] {
			continue
		}
		scope := "default"
		if model.tenant != "" {
			scope = str(row[model.tenant])
		}
		values := make([]any, len(model.identity))
		for i, name := range model.identity {
			values[i] = row[name]
		}
		local := sourceIdentity(values)
		if table != model.root || row == nil || scope == "" || local == nil || len(c.keys[key]) >= 5000 {
			c.refresh[key] = true
			delete(c.keys, key)
			continue
		}
		if c.keys[key] == nil {
			c.keys[key] = map[workerPair]bool{}
		}
		c.keys[key][workerPair{scope, str(local)}] = true
	}
}

func (c *workerChanges) consume(ctx context.Context, db *sql.DB, state M) (string, error) {
	settings, position := obj(decode(state["settings"])), str(state["position_token"])
	switch state["driver"] {
	case "postgresql":
		if !apiSubset(slices.Collect(maps.Keys(c.targets)), apiStrings(settings["tables"])) {
			return "", fault(409, "cdc-coverage")
		}
		return c.postgres(ctx, db, settings, position)
	case "sqlserver":
		return c.sqlserver(ctx, db, settings, position)
	case "oracle":
		return c.oracle(ctx, db, position)
	}
	return "", fault(422, "cdc-source")
}
