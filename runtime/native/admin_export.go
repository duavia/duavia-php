package main

import (
	"errors"
	"maps"
	"slices"
)

func (a admRequest) allowExport(id, key string) error {
	connection, err := one(a.db,"SELECT channel FROM ixl_connections WHERE scope_id=? AND connection_id=? FOR SHARE",a.scope,id)
	if err != nil {return err}
	if connection["channel"] == "network" {return fault(403,"denied")}
	_, fields, err := apiGrant(a.db, a.scope, id, key, "export")
	if err != nil {
		return err
	}
	mapped, err := one(a.db, `SELECT 1 FROM ixl_rest_mappings WHERE scope_id=? AND connection_id=? AND object_key=?
        AND direction='outbound' LIMIT 1`, a.scope, id, key)
	if err != nil || mapped == nil {
		return err
	}
	mapping, err := apiMapping(a.db, a.scope, id, key, "outbound", "export")
	if err != nil {
		return err
	}
	if mapping == nil || !apiSubset(slices.Collect(maps.Keys(obj(mapping["fields"]))), fields) {
		return fault(403, "export-mapping")
	}
	return nil
}

func (a admRequest) exportOptions() (M, error) {
	pairs, err := rows(a.db, `SELECT p.connection_id,c.connection_key,p.object_key
        FROM ixl_permissions p JOIN ixl_connections c USING(scope_id,connection_id)
        LEFT JOIN ixl_initial_exports i ON i.scope_id=p.scope_id AND i.connection_id=p.connection_id AND i.object_key=p.object_key
        WHERE p.scope_id=? AND c.status='active' AND p.direction='inbound'
        AND p.operation='export' AND i.batch_id IS NULL ORDER BY c.connection_key,p.object_key`, a.scope)
	if err != nil {
		return nil, err
	}
	items := []M{}
	for _, pair := range pairs {
		if err := a.allowExport(str(pair["connection_id"]), str(pair["object_key"])); err != nil {
			var f *Fault
			if errors.As(err, &f) && (f.Status == 403 || f.Status == 404) {
				continue
			}
			return nil, err
		}
		items = append(items, pair)
	}
	return M{"items": items}, nil
}

func (a admRequest) startExport() (M, error) {
	id, key := admText(a.body["connection_id"]), admText(a.body["object_key"])
	admCheck(len(a.body) == 2 && apiID(id, 96) && apiID(key, 48), "invalid-document")
	if !a.running() {
		return nil, fault(503, "unavailable")
	}
	if err := a.allowExport(id, key); err != nil {
		return nil, err
	}
	batch, request := token(), token()
	result := M{"batch_id": batch, "request_id": request, "status": "pending"}
	args := []any{a.scope, id, key, batch, request}
	suffix := "(scope_id,connection_id,object_key,batch_id,request_id) VALUES(?,?,?,?,?)"
	if err := exec(a.db, "INSERT INTO ixl_initial_exports"+suffix, args...); err != nil {
		return nil, err
	}
	fingerprint := jsonText([]any{key, "export", nil, M{}, M{}, nil, nil})
	if err := exec(a.db, `INSERT INTO ixl_inbox
        (request_id,scope_id,connection_id,idempotency_key,fingerprint,correlation_id,object_key,operation,data,expected,result)
        VALUES(?,?,?,?,?,?,?,'export','{}','{}',?)`, request, a.scope, id, token(), fingerprint, token(), key, jsonText(result)); err != nil {
		return nil, err
	}
	return result, exec(a.db, "INSERT INTO ixl_exports"+suffix, args...)
}
