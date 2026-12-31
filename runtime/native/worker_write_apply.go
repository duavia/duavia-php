package main

import (
	"context"
)

func (w *workerMutation) apply(ctx context.Context) (string, error) {
	var mapped M
	if err := w.businessRoute(); err != nil {
		return "", err
	}
	var err error
	if w.external != "" {
		mapped, err = one(w.tx, `SELECT local_key,status FROM ixl_identity_map WHERE scope_id=? AND connection_id=?
   AND object_key=? AND external_id=? FOR UPDATE`, w.scope, w.cid, w.key, w.external)
		if err != nil {
			return "", err
		}
		w.local = str(mapped["local_key"])
	}
	w.data, err = w.normalize(w.data)
	if err != nil {
		return "", err
	}
	root := str(w.row["root_event_id"])
	if root != "" && w.local != "" {
		previous, err := one(w.tx, `SELECT operation,effect FROM ixl_causality WHERE scope_id=? AND root_event_id=?
    AND object_key=? AND logical_identity=MD5(?) FOR UPDATE`, w.scope, root, w.key, w.local)
		if err != nil {
			return "", err
		}
		if previous != nil {
			effect := obj(decode(previous["effect"]))
			if previous["operation"] != w.op || effect == nil || !workerEqual(effect, w.data) {
				return "", fault(409, "causal-conflict")
			}
			return w.external, nil
		}
	}
	w.expected, err = w.normalize(w.expected)
	if err != nil {
		return "", err
	}
	if err = w.preconditions(mapped); err != nil {
		return "", err
	}
	if deferred, err := w.deferBusiness(); err != nil || deferred {
		return "", err
	}
	contextRequired := w.source == nil && w.mode != "rest" && w.mode != "plugin"
	if contextRequired {
		err = exec(w.tx, `INSERT INTO ixl_write_context(connection_id,scope_id,origin_connection_id,correlation_id,root_event_id)
    VALUES(CONNECTION_ID(),?,?,?,?)`, w.scope, w.cid, w.row["correlation_id"], root)
		if err != nil {
			return "", err
		}
	}
	if w.mode == "sql" || w.mode == "manual" {
		err = w.dml()
	} else {
		err = w.business(ctx)
	}
	if err != nil {
		return "", err
	}
	if w.op != "delete" {
		w.after, err = w.read()
		if err != nil {
			return "", err
		}
	}
	if w.op == "create" {
		w.external, err = apiExternal(w.tx, w.scope, w.cid, w.key, w.local, w.external, false)
		if err != nil {
			return "", err
		}
	}
	if root != "" {
		effect := jsonText(w.data)
		if mysql40(){
			err=exec(w.tx,`INSERT INTO ixl_causality(scope_id,root_event_id,object_key,logical_identity,request_id,operation,effect)
				VALUES(?,?,?,MD5(?),?,?,?)`,w.scope,root,w.key,w.local,w.request,w.op,effect)
		} else {
			err = exec(w.tx, `INSERT INTO ixl_causality(scope_id,root_event_id,object_key,logical_identity,request_id,operation,effect)
   VALUES(?,?,?,MD5(?),?,?,?) ON DUPLICATE KEY UPDATE request_id=?,operation=?,effect=?`,
			w.scope, root, w.key, w.local, w.request, w.op, effect, w.request, w.op, effect)
		}
		if err != nil {
			return "", err
		}
	}
	if contextRequired {
		err = exec(w.tx, "DELETE FROM ixl_write_context WHERE connection_id=CONNECTION_ID()")
	}
	return w.external, err
}
