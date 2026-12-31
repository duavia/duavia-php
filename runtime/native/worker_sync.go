package main

import (
	"context"
	"errors"
	"slices"
)

func (s *Server) workerSync(ctx context.Context) error {
	if s.watchMysqlSource() {return s.watchMysql(ctx)}
	return s.workerSnapshot(ctx)
}

func (s *Server) workerSnapshot(ctx context.Context) error {
	cfg := obj(s.Config["source"])
	if cfg == nil {
		return nil
	}
	var state M
	changed := false
	err := s.workerTransaction(s.SQL, func(tx *workerTx) error {
		var err error
		switch cfg["driver"] {
		case "sqlserver", "oracle", "postgresql":
			state, err = one(tx, "SELECT * FROM ixl_source_cdc WHERE slot=1 FOR UPDATE")
			if err != nil {
				return err
			}
			if state != nil && cfg["driver"] != state["driver"] {
				return fault(409, "cdc-source")
			}
		}
		entries, err := rows(tx, "SELECT definition FROM ixl_objects WHERE status='active' ORDER BY object_key")
		if err != nil {
			return err
		}
		models := make([]*shape, len(entries))
		for i, entry := range entries {
			models[i] = shapeOf(obj(decode(entry["definition"])))
		}
		if len(models) == 0 && state == nil {
			return nil
		}
		db, err := s.source(cfg)
		if err != nil {
			return err
		}
		defer db.Close()
		updates := workerTrack(models)
		tracked := apiStrings(decode(state["tracked"]))
		position := ""
		if state != nil {
			position, err = updates.consume(ctx, db, state)
			if err != nil {
				return err
			}
		}
		ready := []string{}
		for _, model := range models {
			if ctx.Err() != nil {
				return ctx.Err()
			}
			if !s.running() {
				return fault(503, "paused")
			}
			key := model.key
			full := updates.refresh[key] || !slices.Contains(tracked, key)
			if !full && len(updates.keys[key]) == 0 {
				ready = append(ready, key)
				continue
			}
			lock:=" FOR UPDATE"
			if !s.watchMysqlSource(){lock+=" SKIP LOCKED"}
			current, err := one(tx, "SELECT definition FROM ixl_objects WHERE object_key=? AND status='active'"+lock,key)
			if err != nil {
				return err
			}
			if current == nil || jsonText(decode(current["definition"])) != jsonText(model.def) {
				continue
			}
			pending, err := one(tx, `SELECT request_id FROM ixl_inbox WHERE object_key=? AND
     (status='processing' OR (status='pending' AND attempt_no>0)) LIMIT 1`, key)
			if err != nil {
				return err
			}
			if pending != nil {
				continue
			}
			if full {
				err = s.workerCompare(ctx, tx, db, model, &changed)
			} else {
				err = s.workerAffected(ctx, tx, db, model, updates.keys[key], &changed)
			}
			if err != nil {
				return err
			}
			ready = append(ready, key)
		}
		if state == nil {
			return nil
		}
		if !slices.Equal(ready, tracked) || state["problem"] != nil {
			changed = true
		}
		return exec(tx, "UPDATE ixl_source_cdc SET position_token=?,tracked=?,problem=NULL WHERE slot=1", position, jsonText(ready))
	})
	if err != nil && state != nil && ctx.Err() == nil {
		code := "cdc-source"
		var issue *Fault
		if errors.As(err, &issue) {
			code = issue.Code
		}
		if code != "paused" && code != state["problem"] {
			if exec(s.SQL, "UPDATE ixl_source_cdc SET problem=? WHERE slot=1 AND configuration_id=?", code, state["configuration_id"]) == nil {
				s.publish("")
			}
		}
	}
	if err == nil && changed {
		s.publish("")
	}
	return err
}

func (s *Server) workerAffected(ctx context.Context, tx *workerTx, db DB, model *shape, keys map[workerPair]bool, changed *bool) error {
	for pair := range keys {
		if ctx.Err() != nil {
			return ctx.Err()
		}
		if !s.running() {
			return fault(503, "paused")
		}
		next, err := s.sourceRecord(db, model.def, pair.scope, pair.local)
		if err != nil {
			return err
		}
		if next != nil && next["id"] != pair.local {
			return fault(409, "source-identity")
		}
		old, err := workerPrevious(tx, model.key, pair.scope, pair.local)
		if err != nil {
			return err
		}
		if jsonText(old) == jsonText(next) {
			continue
		}
		if err = workerSourceChange(tx, model.def, pair.scope, old, next, nil, nil, nil); err != nil {
			return err
		}
		*changed = true
	}
	return nil
}
