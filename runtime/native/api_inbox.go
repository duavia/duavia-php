package main

import (
	"database/sql"
	"maps"
	"slices"
	"strings"
)

func apiRequestStatus(db DB, scope, conn, id string) (M, error) {
	found, err := one(db, `SELECT i.result,i.status FROM ixl_inbox i JOIN ixl_permissions p
        USING(scope_id,connection_id,object_key,operation) WHERE i.scope_id=? AND i.connection_id=?
        AND i.request_id=? AND p.direction='inbound'`, scope, conn, id)
	if err != nil {
		return nil, err
	}
	if found == nil {
		return nil, fault(404, "not-found")
	}
	return apiReceipt(found, id), nil
}

func apiReceipt(row M, id string) M {
	if result := obj(decode(row["result"])); result != nil {
		return result
	}
	return M{"request_id": id, "status": row["status"]}
}

func (s *Server) apiEvent(scope, conn, idem string, event M, network ...bool) (any, error) {
	allowed := []string{"event_id", "root_event_id", "correlation_id", "delivery_id", "object_key", "operation", "expected", "data"}
	if !apiSubset(slices.Collect(maps.Keys(event)), allowed) {
		return nil, fault(422, "invalid-document")
	}
	if event["event_id"] != idem {
		return nil, fault(422, "event-id")
	}
	for _, k := range allowed[:4] {
		if !apiID(event[k], 96) {
			return nil, fault(422, "invalid-id")
		}
	}
	key, op := str(event["object_key"]), str(event["operation"])
	if !slices.Contains([]string{"create", "update", "delete"}, op) {
		return nil, fault(422, "event-operation")
	}
	_, fields, err := apiGrant(s.SQL, scope, conn, key, op)
	if err != nil {
		return nil, err
	}
	read, _, err := apiGrantRule(s.SQL, scope, conn, key, "inbound", "read")
	if err != nil {
		return nil, err
	}
	data := obj(event["data"])
	permitted := append(append(slices.Clone(fields), read...), "id")
	if !apiID(data["id"], 160) || !apiSubset(slices.Collect(maps.Keys(data)), permitted) {
		return nil, fault(422, "invalid-document")
	}
	changes := M{}
	for k, v := range data {
		if k != "id" && op != "delete" && slices.Contains(fields, k) {
			changes[k] = v
		}
	}
	row, err := one(s.SQL, "SELECT relay FROM ixl_connections WHERE scope_id=? AND connection_id=?", scope, conn)
	if err != nil {
		return nil, err
	}
	var root any
	if yes(row["relay"]) {
		root = event["root_event_id"]
	}
	expected := M{}
	if v, ok := event["expected"]; ok {
		expected = obj(v)
	}
	return s.apiReceive(scope, conn, idem, key, op, data["id"], changes, expected, root, event["correlation_id"], event, network...)
}

func (s *Server) apiReceive(scope, conn, idem, key, op string, external any, data, expected M, root, correlation any, event M, network ...bool) (any, error) {
	if !apiID(idem, 192) || strings.Contains(idem, ",") || !apiID(key, 48) || external != nil && !apiID(external, 160) {
		return nil, fault(422, "invalid-id")
	}
	if !s.running() {
		return nil, fault(503, "unavailable")
	}
	fingerprint := jsonText([]any{key, op, external, data, expected, root, event})
	id := token()
	if correlation == nil {
		correlation = token()
	}
	var result M
	err := transaction(s.SQL, func(tx *sql.Tx) error {
		if len(network) != 0 && network[0] {
			if _, err := networkConnection(tx, scope, conn); err != nil {return err}
		}
		if err := apiCheck(tx, scope, conn, key, op, data, expected); err != nil {
			return err
		}
		if err := exec(tx, `INSERT INTO ixl_inbox
            (request_id,scope_id,connection_id,idempotency_key,fingerprint,root_event_id,correlation_id,
             object_key,operation,external_id,data,expected)
             VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON DUPLICATE KEY UPDATE request_id=request_id`,
			id, scope, conn, idem, fingerprint, root, correlation, key, op, external, jsonText(data), jsonText(expected)); err != nil {
			return err
		}
		row, err := one(tx, `SELECT request_id,fingerprint,status,result FROM ixl_inbox
            WHERE scope_id=? AND connection_id=? AND idempotency_key=? FOR UPDATE`, scope, conn, idem)
		if err != nil {
			return err
		}
		if str(row["fingerprint"]) != fingerprint && jsonText(decode(row["fingerprint"])) != fingerprint {
			return fault(409, "idempotency-conflict")
		}
		request := str(row["request_id"])
		if request == id && op == "create" && external != nil && root == nil {
			found, err := one(tx, `SELECT 1 FROM ixl_identity_map WHERE scope_id=? AND connection_id=?
                              AND object_key=? AND external_id=?`, scope, conn, key, external)
			if err != nil {
				return err
			}
			if found != nil {
				return fault(409, "identity-conflict")
			}
		}
		result = apiReceipt(row, request)
		return nil
	})
	if err == nil {
		s.publish(scope)
	}
	return result, err
}
