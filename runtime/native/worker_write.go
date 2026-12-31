package main

import (
	"context"
	"database/sql"
)

type workerMutation struct {
	s                                                           *Server
	model                                                       *shape
	tx, store                                                   *sql.Tx
	source                                                      *sql.DB
	driver, scope, cid, key, op, request, external, local, mode string
	row, def, data, expected, before, after, route              M
}

func (s *Server) workerWrite(ctx context.Context, tx *sql.Tx, row, data, expected M) (string, error) {
	w := workerMutation{s: s, tx: tx, store: tx, driver: "mysql", row: row, data: data, expected: expected,
		scope: str(row["scope_id"]), cid: str(row["connection_id"]), key: str(row["object_key"]),
		request: str(row["request_id"]), op: str(row["operation"]), external: str(row["external_id"])}
	var err error
	w.def, err = apiDefinition(s.SQL, w.key)
	if err != nil {
		return "", err
	}
	w.model = shapeOf(w.def)
	if cfg := obj(s.Config["source"]); cfg != nil {
		return w.writeSource(ctx, cfg)
	}
	return w.apply(ctx)
}

func (w *workerMutation) read() (M, error) {
	var record M
	var err error
	if w.source != nil {
		record, err = w.s.sourceRecord(w.store, w.def, w.scope, w.local)
	} else {
		record, err = apiRecord(w.tx, w.scope, w.key, w.local, true)
	}
	if err != nil {
		return nil, err
	}
	if record == nil {
		return nil, fault(404, "not-found")
	}
	allowed, err := apiMatches(w.s.SQL, w.scope, w.cid, w.key, "inbound", w.op, record)
	if err != nil {
		return nil, err
	}
	if !allowed {
		return nil, fault(404, "not-found")
	}
	return record, nil
}

func workerEqual(record, data M) bool {
	for key, value := range data {
		current, ok := record[key]
		if !ok || jsonText(value) != jsonText(current) {
			return false
		}
	}
	return true
}

func (w *workerMutation) normalize(input M) (M, error) {
	out, fields := M{}, apiFields(w.def)
	for key, value := range input {
		field := fields[key]
		if target := str(field["mapping"]); target != "" && value != nil {
			local, err := apiLocal(w.tx, w.scope, w.cid, target, str(value), false)
			if err != nil {
				return nil, err
			}
			value = local
		}
		out[key] = apiNormalized(field, value)
	}
	return out, nil
}

func (w *workerMutation) preconditions(mapped M) error {
	if w.op == "create" {
		if mapped != nil {
			return fault(409, "identity-conflict")
		}
		if root := str(w.row["root_event_id"]); root != "" {
			exists, err := one(w.tx, "SELECT 1 FROM ixl_causality WHERE scope_id=? AND object_key=? AND root_event_id=? LIMIT 1 FOR UPDATE", w.scope, w.key, root)
			if err != nil {
				return err
			}
			if exists != nil {
				return fault(409, "identity-unresolved")
			}
		}
		return nil
	}
	if mapped["status"] != "active" {
		return fault(404, "not-found")
	}
	if w.route["status"] == "dispatch" {
		w.before = obj(decode(w.route["before_data"]))
		ok, err := apiMatches(w.s.SQL, w.scope, w.cid, w.key, "inbound", w.op, w.before)
		if err != nil {
			return err
		}
		if !ok || w.before["id"] != w.local {
			return fault(409, "business-review-changed")
		}
	} else {
		current, err := w.read()
		if err != nil {
			return err
		}
		w.before = current
	}
	for _, key := range apiStrings(apiOps(w.def, w.op)["expectedOnChange"]) {
		if value, ok := w.data[key]; ok && !workerEqual(w.before, M{key: value}) {
			if _, exists := w.expected[key]; !exists {
				return fault(422, "expected-required-"+key)
			}
		}
	}
	if !workerEqual(w.before, w.expected) {
		return fault(409, "expected-mismatch")
	}
	return nil
}
