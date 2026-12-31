package main

import (
	"database/sql"
	"maps"
)

func (a admRequest) activatePartner(db *sql.DB, plans []*objectPlan, objects []M, partner, endpoint, destination string, single bool) (M, error) {
	for _, p := range plans {
		if e := p.prepare(true); e != nil {
			return nil, e
		}
	}
	result := M{"endpoint": endpoint, "partner": partner}
	err := transaction(db, func(tx *sql.Tx) error {
		for _, p := range plans {
			if e := p.activate(tx, true); e != nil {
				return e
			}
		}
		a.db = tx
		material := a.body["token"]
		a.body = M{"channel": "https", "connection_key": partner, "destination": destination}
		created, e := a.connection()
		if e != nil {
			return e
		}
		id := created["connection_id"]
		if destination != "" {
			a.body = M{"connection_id": id, "kind": "outbound", "material": material}
			if _, e = a.credential(); e != nil {
				return e
			}
		}
		a.body = M{"connection_id": id, "kind": "bearer"}
		credential, e := a.credential()
		if e != nil {
			return e
		}
		maps.Copy(result, created)
		maps.Copy(result, credential)
		keys := []string{}
		for _, o := range objects {
			keys = append(keys, str(o["key"]))
			for _, v := range arr(o["grants"]) {
				a.body = maps.Clone(obj(v))
				a.body["connection_id"] = id
				a.body["object_key"] = o["key"]
				if e = a.permission(); e != nil {
					return e
				}
			}
			for _, v := range arr(o["links"]) {
				route := obj(v)
				stored := M{"paths": route["fields"], "compiled": route["compiled"], "transforms": route["transforms"]}
				e = exec(tx, `INSERT INTO ixl_rest_mappings(scope_id,connection_id,object_key,direction,operation,method,path,fields,format,root)
 VALUES(?,?,?,?,?,?,?,?,'json','')`, a.scope, id, o["key"], route["direction"], route["operation"], route["method"], route["path"], jsonText(stored))
				if e != nil {
					return e
				}
			}
		}
		if single {
			result["object_key"] = keys[0]
		} else {
			result["objects"] = keys
		}
		return nil
	})
	return result, err
}
