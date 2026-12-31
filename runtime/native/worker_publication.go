package main

import (
	"slices"
)

func workerTargets(db DB, event, data M) ([]M, map[string]M, error) {
	list, err := rows(db, `SELECT c.connection_id,c.destination,c.channel,c.topic_arn,c.queue_url,
		p.direction,p.operation,p.fields,p.record_filter
		FROM ixl_permissions p JOIN ixl_connections c USING(scope_id,connection_id)
		JOIN ixl_scopes s ON c.scope_id=s.scope_id
		WHERE p.scope_id=? AND p.object_key=? AND c.status='active' AND s.status='active'
		AND ((p.direction='inbound' AND p.operation IN ('read','export'))
		OR (p.direction='outbound' AND p.operation=?))
		AND (c.destination IS NOT NULL OR (c.channel='aws' AND c.topic_arn IS NOT NULL)
		OR (c.channel='cloudflare' AND c.queue_url IS NOT NULL)) ORDER BY c.connection_id FOR SHARE`,
		event["scope_id"], event["object_key"], event["operation"])
	if err != nil {
		return nil, nil, err
	}
	var ordered = []M{}
	targets := map[string]M{}
	for _, r := range list {
		if r["record_filter"] != nil && !apiEvaluate(obj(decode(r["record_filter"])), data) {
			continue
		}
		id := str(r["connection_id"])
		if targets[id] == nil {
			entry := M{"id": id, "read": []string{}, "send": []string{}, "export": []string{}}
			ordered = append(ordered, entry)
			targets[id] = M{"acl": entry, "route": r}
		}
		op := str(r["operation"])
		if r["direction"] == "outbound" {
			op = "send"
		}
		obj(targets[id]["acl"])[op] = apiStrings(decode(r["fields"]))
	}
	return ordered, targets, nil
}

func workerAllowed(event, definition, target M) []string {
	sets := [][]string{apiStrings(apiOps(definition, "read")["fields"]), apiStrings(target["read"]), apiStrings(target["send"])}
	if event["operation"] == "export" {
		sets = append(sets, apiStrings(apiOps(definition, "export")["fields"]), apiStrings(target["export"]))
	}
	return apiIntersection(sets...)
}

func (s *Server) workerPlan(channel *workerPipe, cmd M) (string, error) {
	scope := ""
	err := s.workerTransaction(s.SQL, func(tx *workerTx) error {
		event, err := one(tx, "SELECT * FROM ixl_outbox WHERE event_id=? FOR UPDATE", cmd["id"])
		if err != nil {
			return err
		}
		if event == nil {
			return fault(503, "missing-outbox-event")
		}
		if event["planned_at"] != nil {
			return nil
		}
		key := str(event["object_key"])
		row, err := one(tx, "SELECT definition FROM ixl_objects WHERE object_key=?", key)
		if err != nil {
			return err
		}
		def, data := obj(decode(row["definition"])), obj(decode(event["data"]))
		if def == nil || data == nil {
			return fault(409, "outbox-definition")
		}
		scope = str(event["scope_id"])
		list, targets, err := workerTargets(tx, event, data)
		if err != nil {
			return err
		}
		if channel==nil {
			return s.planOutbox(tx,event,def,data,list,targets)
		}
		err = channel.send(M{"operation": event["operation"], "origin": event["origin_connection_id"],
			"destination": event["destination_id"], "fields": apiStrings(apiOps(def, "read")["fields"]),
			"exportFields": apiStrings(apiOps(def, "export")["fields"]), "targets": list})
		if err != nil {
			return err
		}
		for {
			item, err := channel.read("emit", "planned")
			if err != nil {
				return err
			}
			if !s.running() {
				return fault(503, "paused")
			}
			if item["type"] == "planned" {
				break
			}
			id, fields := str(item["id"]), apiStrings(item["fields"])
			target := targets[id]
			if target == nil || id == event["origin_connection_id"] || event["destination_id"] != nil && id != event["destination_id"] ||
				!slices.Contains(fields, "id") || !apiSubset(fields, workerAllowed(event, def, obj(target["acl"]))) {
				return workerProtocol
			}
			delete(targets, id)
			if err = workerEnqueue(tx, event, def, data, obj(target["route"]), fields); err != nil {
				return err
			}
			if err = channel.send(M{"ok": true}); err != nil {
				return err
			}
		}
		position := M{"file": cmd["file"], "pos": cmd["pos"], "row": cmd["row"]}
		return workerOne(tx, "UPDATE ixl_outbox SET planned_at=UTC_TIMESTAMP(6),cdc_position=? WHERE event_id=?", jsonText(position), cmd["id"])
	})
	return scope, err
}

func workerInsert(db *workerTx, scope, cid, key string, local, event, request any, endpoint string, body M) error {
	if db.delivery==nil {db.delivery=map[[2]string]bool{}}
	db.delivery[[2]string{scope,cid}]=true
	id := uuid()
	body["delivery_id"] = id
	return exec(db, `INSERT INTO ixl_deliveries(delivery_id,scope_id,destination_id,object_key,local_key,event_id,
		request_id,routed_to,body) VALUES(?,?,?,?,?,?,?,?,?)`, id, scope, cid, key, local, event, request, endpoint, jsonText(body))
}

func workerEnqueue(db *workerTx, event, def, data, route M, fields []string) error {
	scope, cid, key, op := str(event["scope_id"]), str(route["connection_id"]), str(event["object_key"]), str(event["operation"])
	endpoint, mapping, snapshot, err := workerRoute(db, route, scope, cid, key, op)
	if err != nil || endpoint == "" {
		return err
	}
	body := M{}
	for _, k := range []string{"event_id", "root_event_id", "correlation_id", "object_key", "operation", "batch_id"} {
		if event[k] != nil {
			body[k] = event[k]
		}
	}
	if snapshot != nil {
		body["_rest"] = snapshot
	}
	protected := M{}
	for name, spec := range obj(mapping["transforms"]) {
		if op := obj(spec)["op"]; op == "mask" || op == "redact" {
			protected[name] = spec
		}
	}
	local := str(event["local_key"])
	projected, err := apiProject(db, scope, cid, def, local, data, fields, true)
	if err != nil {
		return err
	}
	body["data"] = apiApplyMasks(protected, projected)
	rule := apiOps(def, op)
	expected := append(apiStrings(rule["expected"]), apiStrings(rule["expectedOnChange"])...)
	if prev := apiIntersection(fields, expected); len(prev) > 0 && event["expected"] != nil {
		old, err := apiProject(db, scope, cid, def, local, obj(decode(event["expected"])), prev, true)
		if err != nil {
			return err
		}
		if len(old) > 0 {
			body["expected"] = apiApplyMasks(protected, old)
		}
	}
	return workerInsert(db, scope, cid, key, local, event["event_id"], nil, endpoint, body)
}
