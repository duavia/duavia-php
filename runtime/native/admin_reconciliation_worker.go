package main

import (
	"context"
	"database/sql"
	"errors"
	"time"
)

func (s *Server) adminReconciliation(ctx context.Context) {
	timer := time.NewTicker(time.Second)
	defer timer.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-timer.C:
			if s.running() && s.health()["disk"] != "critical" {
				s.compareNext(ctx)
			}
		}
	}
}

func (s *Server) compareNext(ctx context.Context) {
	job, err := one(s.SQL, `SELECT run_id FROM ixl_reconciliations WHERE status IN ('partner','local')
        ORDER BY updated_at,run_id LIMIT 1`)
	if err != nil || job == nil {
		return
	}
	var run M
	err = transaction(s.SQL, func(tx *sql.Tx) (err error) {
		run, err = one(tx, `SELECT * FROM ixl_reconciliations WHERE run_id=? AND status IN ('partner','local')
            FOR UPDATE SKIP LOCKED`, job["run_id"])
		if err != nil || run == nil {
			return err
		}
		return s.compareStep(ctx, tx, run)
	})
	if run == nil || ctx.Err() != nil {
		return
	}
	if err != nil {
		code := "unavailable"
		var f *Fault
		if errors.As(err, &f) {
			code = f.Code
		}
		err = transaction(s.SQL, func(tx *sql.Tx) error {
			if err := admAffected(tx, `UPDATE ixl_reconciliations SET status='failed',issue=?,cursor_data=NULL
                WHERE run_id=? AND revision=?`, code, run["run_id"], run["revision"]); err != nil {
				return err
			}
			return exec(tx, "DELETE FROM ixl_reconciliation_rows WHERE run_id=?", run["run_id"])
		})
		if err != nil {
			return
		}
	}
	s.publish(str(run["scope_id"]))
}

func (s *Server) compareStep(ctx context.Context, db DB, run M) error {
	scope, id, key := str(run["scope_id"]), str(run["connection_id"]), str(run["object_key"])
	config, err := admCompareAccess(db, scope, id, key)
	if err != nil {
		return err
	}
	if run["contract"] != config.contract {
		return fault(422, "reconciliation-changed")
	}
	var cursor, after, resume any
	if stored := str(run["cursor_data"]); stored != "" {
		raw, err := s.open(stored)
		if err != nil {
			return err
		}
		cursor = decode(raw)
		if cursor == nil {
			return fault(422, "partner-cursor")
		}
	}
	if run["status"] == "partner" {
		after, err = s.partnerPage(ctx, db, run, config, cursor)
		if err != nil {
			return err
		}
		if after == nil {
			run["status"] = "local"
		}
	} else {
		batch, err := apiScan(db, scope, id, key, config.definition, config.fields, nil, nil, cursor, 100)
		if err != nil {
			return err
		}
		for _, raw := range arr(batch["items"]) {
			if err = s.compareRecord(db, run, config.fields, obj(raw)); err != nil {
				return err
			}
		}
		after = batch["next"]
		if after == nil {
			run["status"] = "completed"
			if err = exec(db, `UPDATE ixl_reconciliation_rows SET payload=NULL
                WHERE run_id=? AND payload IS NOT NULL`, run["run_id"]); err != nil {
				return err
			}
		}
	}
	if after != nil {
		resume = s.seal(jsonText(after))
	}
	return admAffected(db, `UPDATE ixl_reconciliations SET status=?,cursor_data=?,revision=revision+1,
        partner_count=?,local_count=?,equal_count=?,changed_count=? WHERE run_id=? AND revision=?`,
		run["status"], resume, run["partner_count"], run["local_count"], run["equal_count"], run["changed_count"],
		run["run_id"], run["revision"])
}

func (s *Server) compareRecord(db DB, run M, fields []string, local M) error {
	alias := local["id"]
	if !apiID(alias, 160) {
		return fault(422, "invalid-id")
	}
	key := run["run_id"]
	row, err := one(db, "SELECT payload FROM ixl_reconciliation_rows WHERE run_id=? AND external_id=?", key, alias)
	if err != nil {
		return err
	}
	run["local_count"] = num(run["local_count"]) + 1
	if row == nil {
		return exec(db, `INSERT INTO ixl_reconciliation_rows(run_id,external_id,reason)
            VALUES(?,?,'partnerMissing')`, key, alias)
	}
	raw, err := s.open(str(row["payload"]))
	if err != nil {
		return err
	}
	remote := obj(decode(raw))
	changes := []string{}
	for _, field := range fields {
		source, ok := local[field]
		target, exists := remote[field]
		if !ok || !exists || jsonText(source) != jsonText(target) {
			changes = append(changes, field)
		}
	}
	if len(changes) > 0 {
		run["changed_count"] = num(run["changed_count"]) + 1
		return exec(db, `UPDATE ixl_reconciliation_rows SET payload=NULL,reason='different',changed_fields=?
            WHERE run_id=? AND external_id=?`, jsonText(changes), key, alias)
	}
	run["equal_count"] = num(run["equal_count"]) + 1
	return exec(db, "DELETE FROM ixl_reconciliation_rows WHERE run_id=? AND external_id=?", key, alias)
}
