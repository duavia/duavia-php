package main

import (
	"context"
)

func workerBackpressure(tx DB, scope, cid string) (bool, error) {
	settings, err := workerSetting(tx)
	if err != nil {
		return false, err
	}
	state, err := one(tx, `SELECT c.backpressure,COUNT(d.delivery_id) AS backlog FROM ixl_connections c
   LEFT JOIN ixl_deliveries d ON d.scope_id=c.scope_id AND d.destination_id=c.connection_id
   AND d.status NOT IN ('accepted','published','abandoned')
   WHERE c.scope_id=? AND c.connection_id=? GROUP BY c.backpressure`, scope, cid)
	if err != nil {
		return false, err
	}
	high := num(settings["backlog_high"])
	if yes(state["backpressure"]) {
		high = min(high, num(settings["backlog_low"]))
	}
	pressure := num(state["backlog"]) >= high
	if pressure != yes(state["backpressure"]) {
		err = exec(tx, "UPDATE ixl_connections SET backpressure=? WHERE scope_id=? AND connection_id=?", pressure, scope, cid)
	}
	return pressure, err
}

func (s *Server) workerExport(ctx context.Context) error {
	if s.health()["disk"] == "critical" {
		return nil
	}
	changed := ""
	err := s.workerTransaction(s.SQL, func(tx *workerTx) error {
		row, err := one(tx, `SELECT e.* FROM ixl_exports e JOIN ixl_objects o ON e.object_key=o.object_key
   JOIN ixl_connections c ON c.scope_id=e.scope_id AND c.connection_id=e.connection_id
   JOIN ixl_initial_exports i ON i.scope_id=e.scope_id AND i.connection_id=e.connection_id
   AND i.object_key=e.object_key AND i.batch_id=e.batch_id AND i.request_id=e.request_id
   WHERE e.status='pending' AND o.status='active' AND c.status='active'
   ORDER BY e.created_at LIMIT 1 FOR UPDATE SKIP LOCKED`)
		if err != nil || row == nil {
			return err
		}
		scope, cid, key := str(row["scope_id"]), str(row["connection_id"]), str(row["object_key"])
		pressure, err := workerBackpressure(tx, scope, cid)
		if err != nil || pressure {
			return err
		}
		if _, _, err = apiGrant(tx, scope, cid, key, "export"); err != nil {
			return err
		}
		rules := []M{}
		for _, permission := range [][2]string{{"inbound", "read"}, {"inbound", "export"}, {"outbound", "export"}} {
			fields, rule, err := apiGrantRule(tx, scope, cid, key, permission[0], permission[1])
			if err != nil {
				return err
			}
			if fields == nil {
				return fault(403, "operation-denied")
			}
			if rule != nil {
				rules = append(rules, rule)
			}
		}
		after := ""
		if cursor := apiStrings(decode(row["cursor_data"])); len(cursor) > 0 {
			after = cursor[0]
		}
		q := "SELECT _key,_data FROM " + apiQuote("ixl_src_"+key) + " WHERE _scope=? AND _key>? ORDER BY _key LIMIT 501 FOR SHARE"
		args := []any{scope, after}
		if obj(s.Config["source"]) != nil {
			q = `SELECT local_key AS _key,data AS _data FROM ixl_source_rows
      WHERE scope_id=? AND local_key>? AND object_key=? ORDER BY local_key LIMIT 501 FOR SHARE`
			args = append(args, key)
		}
		page, err := rows(tx, q, args...)
		if err != nil {
			return err
		}
		count, status, cursor := 0, "completed", "null"
		if len(page) > 500 {
			page = page[:500]
			status, cursor = "pending", jsonText([]string{str(page[499]["_key"])})
		}
		for _, item := range page {
			if ctx.Err() != nil {
				return ctx.Err()
			}
			if !s.running() {
				return fault(503, "paused")
			}
			data := obj(decode(item["_data"]))
			if data == nil || data["id"] != str(item["_key"]) {
				return fault(409, "source-key")
			}
			allowed := true
			for _, rule := range rules {
				if !apiEvaluate(rule, data) {
					allowed = false
					break
				}
			}
			if !allowed {
				continue
			}
			err = exec(tx, `INSERT INTO ixl_export_items(batch_id,object_key,local_key,scope_id,connection_id,data)
    VALUES(?,?,?,?,?,?)`, row["batch_id"], key, item["_key"], scope, cid, item["_data"])
			if err != nil {
				return err
			}
			if yes(s.Config["legacyMysql"]) {
				tx.outbox=true
				err=exec(tx,`INSERT INTO ixl_outbox(event_id,root_event_id,correlation_id,batch_id,scope_id,object_key,destination_id,local_key,operation,data)
					VALUES(?,?,?,?,?,?,?,?,'export',?)`,uuid(),row["batch_id"],row["batch_id"],row["batch_id"],scope,key,cid,item["_key"],item["_data"])
				if err!=nil{return err}
			}
			count++
		}
		err = workerOne(tx, "UPDATE ixl_exports SET cursor_data=?,captured=captured+?,status=? WHERE batch_id=?",
			cursor, count, status, row["batch_id"])
		if err != nil {
			return err
		}
		changed = scope
		if status == "completed" {
			return s.workerComplete(tx, row, M{"status": "applied", "batch_id": row["batch_id"]})
		}
		return nil
	})
	if err == nil && changed != "" {
		s.publish(changed)
	}
	return err
}
