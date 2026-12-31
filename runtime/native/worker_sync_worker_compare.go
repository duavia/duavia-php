package main

import (
	"context"
)

func (s *Server) workerCompare(ctx context.Context, tx *workerTx, db DB, model *shape, changed *bool) error {
	seen := map[workerPair]bool{}
	batch := []M{}
	flush := func() error {
		if ctx.Err() != nil {
			return ctx.Err()
		}
		if !s.running() {
			return fault(503, "paused")
		}
		return workerBatch(tx, model, batch, changed)
	}
	err := s.sourceRecords(db, model.def, func(scope string, row M) error {
		pair := workerPair{scope, str(row["id"])}
		if seen[pair] {
			return fault(409, "duplicate-source-key")
		}
		seen[pair] = true
		batch = append(batch, M{"scope": scope, "data": row})
		if len(batch) < 250 {
			return nil
		}
		if err := flush(); err != nil {
			return err
		}
		batch = batch[:0]
		return nil
	})
	if err != nil {
		return err
	}
	if len(batch) > 0 {
		if err = flush(); err != nil {
			return err
		}
	}
	last := workerPair{}
	for {
		if ctx.Err() != nil {
			return ctx.Err()
		}
		if !s.running() {
			return fault(503, "paused")
		}
		page, err := rows(tx, `SELECT scope_id,local_key FROM ixl_source_rows WHERE object_key=?
   AND (scope_id>? OR (scope_id=? AND local_key>?)) ORDER BY scope_id,local_key LIMIT 500 FOR UPDATE`, model.key, last.scope, last.scope, last.local)
		if err != nil {
			return err
		}
		for _, entry := range page {
			last = workerPair{str(entry["scope_id"]), str(entry["local_key"])}
			if seen[last] {
				continue
			}
			old, err := workerPrevious(tx, model.key, last.scope, last.local)
			if err != nil {
				return err
			}
			if err = workerSourceChange(tx, model.def, last.scope, old, nil, nil, nil, nil); err != nil {
				return err
			}
			*changed = true
		}
		if len(page) < 500 {
			return nil
		}
	}
}
