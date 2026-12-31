package main

import (
	"context"
	"database/sql"
	"errors"
)

func (w *workerMutation) writeSource(ctx context.Context, cfg M) (string, error) {
	if !yes(cfg["writes"]) {
		return "", fault(403, "source-read-only")
	}
	if yes(cfg["internal"]) {
		w.source,w.driver=w.s.DML,str(cfg["driver"])
		id,e:=w.apply(ctx)
		if e!=nil || id=="" || w.before==nil && w.after==nil {return id,e}
		return id,w.reflectSource()
	}
	var err error
	w.source, err = w.s.source(cfg)
	if err != nil {
		return "", err
	}
	defer w.source.Close()
	w.driver = str(cfg["driver"])
	w.store, err = w.source.BeginTx(ctx, nil)
	if err != nil {
		return "", err
	}
	defer func() {
		if w.store != nil {
			w.store.Rollback()
		}
	}()
	var raw string
	query := sourceBind(w.driver, "SELECT payload FROM ixl_receipts WHERE request_id=?")
	err = w.store.QueryRow(query, w.request).Scan(&raw)
	switch {
	case err == nil:
		receipt := obj(decode(raw))
		w.before, w.after, w.external = obj(receipt["old"]), obj(receipt["new"]), str(receipt["external"])
		if w.before == nil && w.after == nil || w.external == "" {
			return "", fault(409, "source-receipt")
		}
		if w.op == "create" {
			local := str(w.after["id"])
			if local == "" {
				return "", fault(409, "source-receipt")
			}
			if _, err = apiExternal(w.tx, w.scope, w.cid, w.key, local, w.external, false); err != nil {
				return "", err
			}
		}
	case errors.Is(err, sql.ErrNoRows):
		w.external, err = w.apply(ctx)
		if err != nil || w.external == "" || w.before == nil && w.after == nil {
			return w.external, err
		}
		payload := jsonText(M{"old": w.before, "new": w.after, "external": w.external})
		query = sourceBind(w.driver, "INSERT INTO ixl_receipts(request_id,payload) VALUES(?,?)")
		if err = exec(w.store, query, w.request, payload); err != nil {
			return "", err
		}
	default:
		return "", err
	}
	if err=w.reflectSource();err!=nil{return "",err}
	return w.external,w.store.Commit()
}

func (w *workerMutation) reflectSource() error {
	record := w.before
	if record == nil {
		record = w.after
	}
	prior, err := workerPrevious(w.tx, w.key, w.scope, str(record["id"]))
	if err != nil {
		return err
	}
	if err = workerSourceChange(w.tx, w.def, w.scope, prior, w.before, nil, nil, nil); err != nil {
		return err
	}
	return workerSourceChange(w.tx, w.def, w.scope, w.before, w.after, w.cid, w.row["root_event_id"], w.row["correlation_id"])
}

func workerPrevious(db DB, key, scope, local string) (M, error) {
	raw, err := one(db, `SELECT data FROM ixl_source_rows WHERE object_key=? AND scope_id=?
   AND local_key=? FOR UPDATE`, key, scope, local)
	if err != nil || raw == nil {
		return nil, err
	}
	data := obj(decode(raw["data"]))
	if data == nil {
		return nil, fault(409, "source-row")
	}
	return data, nil
}

func workerSourceChange(db *workerTx, def M, scope string, old, next M, origin, root, correlation any) error {
	if jsonText(old) == jsonText(next) {
		return nil
	}
	record, op := next, "update"
	if next == nil {
		record, op = old, "delete"
	} else if old == nil {
		op = "create"
	}
	key, local, payload := str(def["key"]), str(record["id"]), jsonText(record)
	if key == "" || local == "" {
		return fault(422, "source-key")
	}
	var expected any
	if old != nil {
		values := M{}
		for _, operation := range []string{"update", "delete"} {
			rule := apiOps(def, operation)
			for _, group := range []string{"expected", "expectedOnChange"} {
				for _, field := range apiStrings(rule[group]) {
					values[field] = old[field]
				}
			}
		}
		if len(values) > 0 {
			expected = jsonText(values)
		}
	}
	var err error
	if next == nil {
		err = exec(db, "DELETE FROM ixl_source_rows WHERE object_key=? AND scope_id=? AND local_key=?", key, scope, local)
	} else if oldMysql() && old!=nil {
		err=exec(db,"UPDATE ixl_source_rows SET data=? WHERE object_key=? AND scope_id=? AND local_key=?",payload,key,scope,local)
	} else if oldMysql() {
		err=exec(db,"INSERT INTO ixl_source_rows(object_key,scope_id,local_key,data) VALUES(?,?,?,?)",key,scope,local,payload)
	} else {
		err = exec(db, `INSERT INTO ixl_source_rows(object_key,scope_id,local_key,data) VALUES(?,?,?,?)
    AS incoming ON DUPLICATE KEY UPDATE data=incoming.data`, key, scope, local, payload)
	}
	if err != nil {
		return err
	}
	id:=uuid()
	if oldMysql() {
		if str(root)=="" {root=id}
		if str(correlation)=="" {correlation=id}
		if err=outboxEffect(db,scope,key,local,str(root),op,payload);err!=nil{return err}
	}
	db.outbox=true
	return exec(db, `INSERT INTO ixl_outbox(event_id,root_event_id,correlation_id,origin_connection_id,
    object_key,scope_id,local_key,operation,data,expected) VALUES(?,?,?,?,?,?,?,?,?,?)`,
		id, str(root), str(correlation), origin, key, scope, local, op, payload, expected)
}
