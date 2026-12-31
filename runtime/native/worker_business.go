package main

import (
	"context"
	"database/sql"
	"encoding/json"
	"strings"
)

func (w *workerMutation) businessRoute() error {
	route, err := one(w.tx, `SELECT r.mode,r.target,r.token,r.route_id,a.status,a.before_data,a.route_id AS reviewed
   FROM ixl_inbox i LEFT JOIN ixl_business_routes r ON r.scope_id=i.scope_id AND r.object_key=i.object_key AND r.operation=i.operation
   LEFT JOIN ixl_business_reviews a ON a.scope_id=i.scope_id AND a.request_id=i.request_id
   WHERE i.request_id=? AND i.scope_id=? AND i.object_key=? AND i.operation=? FOR SHARE`, w.request, w.scope, w.key, w.op)
	if err != nil {
		return err
	}
	if route == nil {
		return fault(409, "business-request")
	}
	if route["status"] == "rejected" {
		return fault(403, "business-rejected")
	}
	if route["status"] != nil && route["route_id"] != route["reviewed"] {
		return fault(409, "business-route-changed")
	}
	w.mode = str(route["mode"])
	if w.mode == "" {
		w.mode = "sql"
	}
	w.route = route
	return nil
}

func (w *workerMutation) deferBusiness() (bool, error) {
	manual := w.mode == "manual"
	if !manual && w.mode != "rest" && w.mode != "plugin" {
		return false, nil
	}
	if w.route["status"] != nil {
		if manual && (w.route["status"] != "approved" || jsonText(decode(w.route["before_data"])) != jsonText(w.before)) {
			return false, fault(409, "business-review-changed")
		}
		return false, nil
	}
	status := "dispatch"
	if manual {
		status = "pending"
	}
	err := exec(w.tx, `INSERT INTO ixl_business_reviews(request_id,scope_id,route_id,status,before_data)
   VALUES(?,?,?,?,?)`, w.request, w.scope, w.route["route_id"], status, jsonText(w.before))
	if err != nil {
		return false, err
	}
	return true, workerOne(w.tx, `UPDATE ixl_inbox SET status='pending',lease_id=NULL,lease_until=NULL,
   next_attempt_at=IF(?,NULL,UTC_TIMESTAMP(6)),attempt_no=IF(?,0,attempt_no)
   WHERE request_id=? AND scope_id=? AND status='processing'`, manual, manual, w.request, w.scope)
}

func (w *workerMutation) business(ctx context.Context) error {
	fields, filter, err := apiGrantRule(w.s.SQL, w.scope, w.cid, w.key, "inbound", w.op)
	if err != nil {
		return err
	}
	if fields == nil {
		return fault(403, "operation-denied")
	}
	payload := M{"request_id": w.request, "scope_id": w.scope, "connection_id": w.cid, "object_key": w.key,
		"operation": w.op, "external_id": w.row["external_id"], "local_key": decode(w.local), "data": w.data, "expected": w.expected,
		"correlation_id": w.row["correlation_id"], "root_event_id": w.row["root_event_id"], "record_filter": filter}
	target := str(w.route["target"])
	var local any
	switch w.mode {
	case "procedure":
		local, err = w.procedure(target, jsonText(payload))
	case "rest", "plugin":
		if w.route["status"] != "dispatch" {
			return fault(409, "business-review-changed")
		}
		if w.source != nil {
			if err = w.store.Rollback(); err != nil {
				return err
			}
		}
		if w.mode == "plugin" {
			local, err = w.plugin(ctx, target, payload)
		} else {
			local, err = w.post(ctx, target, payload)
		}
		if err == nil && w.source != nil {
			w.store, err = w.source.BeginTx(ctx, nil)
		}
	default:
		return fault(422, "business-route")
	}
	if err != nil {
		return err
	}
	if w.op == "create" {
		switch local.(type) {
		case json.Number:
			if !apiInteger.MatchString(str(local)) {
				return fault(422, "business-local-id")
			}
		case string:
		default:
			return fault(422, "business-local-id")
		}
		if !apiID(str(local), 160) {
			return fault(422, "business-local-id")
		}
		w.local = jsonText([]string{str(local)})
	}
	if w.op == "delete" {
		keys, _, err := w.identity()
		if err != nil {
			return err
		}
		exists, err := w.lookup(str(w.def["root"]), keys)
		if err != nil {
			return err
		}
		if exists {
			return fault(409, "business-delete")
		}
	}
	return nil
}

func (w *workerMutation) procedure(target, payload string) (any, error) {
	parts := strings.Split(target, ".")
	for i, name := range parts {
		if !apiName.MatchString(name) {
			return nil, fault(422, "business-procedure")
		}
		parts[i] = sourceQuote(w.driver, name)
	}
	routine := strings.Join(parts, ".")
	var local sql.NullString
	var err error
	switch w.driver {
	case "mysql", "mysql-odbc", "mariadb":
		if err = exec(w.store, "SET @ixl_local_id=NULL"); err != nil {
			return nil, err
		}
		if err = exec(w.store, "CALL "+routine+"(?,@ixl_local_id)", payload); err != nil {
			return nil, err
		}
		err = w.store.QueryRow("SELECT @ixl_local_id").Scan(&local)
	case "postgresql":
		err = w.store.QueryRow("CALL "+routine+"($1,NULL)", payload).Scan(&local)
	case "sqlserver":
		err = w.store.QueryRow("SET NOCOUNT ON; DECLARE @k nvarchar(1024); EXEC "+routine+" ?,@k OUTPUT; SELECT @k", payload).Scan(&local)
	case "oracle":
		var id string
		err = exec(w.store, "BEGIN "+routine+"(:1,:2); END;", payload, sql.Out{Dest: &id})
		return id, err
	default:
		return nil, fault(422, "business-procedure")
	}
	return local.String, err
}
