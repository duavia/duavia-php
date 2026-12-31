package main

import (
	"regexp"
	"slices"
	"strings"
	"time"
	"unicode/utf8"
)

var admViews = map[string]struct{ table, scope, order, projection string }{
	"objects": {"ixl_objects", "", "updated_at", "object_key,label,status,(draft IS NOT NULL) AS changes,updated_at"},
	"connections": {"ixl_connections", "scope_id", "connection_key",
		"connection_key,channel,status,connection_id,destination,callback,relay,topic_arn,queue_url,inbound_queue_url,sns_dlq,sqs_dlq"},
	"credentials": {"ixl_credentials", "scope_id", "valid_from",
		"connection_id,kind,credential_id,status,valid_from,expires_at,revoked_at"},
	"permissions": {"ixl_permissions", "scope_id", "object_key",
		"object_key,connection_id,direction,operation,fields,record_filter,masks"},
	"identities": {"ixl_identity_map m JOIN ixl_connections c USING(scope_id,connection_id)", "m.scope_id", "object_key",
		"object_key,connection_key,external_id,CONVERT(local_key USING utf8mb4) AS identity_key,m.status AS status,connection_id,logical_identity"},
	"inbox": {"ixl_inbox", "scope_id", "created_at",
		"created_at,object_key,operation,status,connection_id,correlation_id,request_id,external_id,attempt_no,updated_at,next_attempt_at,result"},
	"outbox": {"ixl_outbox", "scope_id", "created_at",
		"created_at,object_key,operation,planned_at,COALESCE(origin_connection_id,destination_id) AS connection_id,correlation_id,event_id,root_event_id,batch_id,cdc_position"},
	"deliveries": {"ixl_deliveries d LEFT JOIN ixl_outbox o ON d.scope_id=o.scope_id AND o.event_id=d.event_id LEFT JOIN ixl_inbox i ON d.scope_id=i.scope_id AND i.connection_id=d.destination_id AND i.request_id=d.request_id",
		"d.scope_id", "created_at", "d.created_at AS created_at,d.object_key AS object_key,d.status AS status,d.destination_id AS connection_id,d.attempt_no AS attempt_no,d.error_code AS error_code,d.next_attempt_at AS next_attempt_at,d.delivery_id AS delivery_id,d.event_id AS event_id,d.request_id AS request_id,COALESCE(o.correlation_id,i.correlation_id) AS correlation_id"},
	"exports": {"ixl_exports", "scope_id", "created_at", "created_at,object_key,status,captured,batch_id,connection_id,request_id"},
	"access": {"ixl_admins a JOIN ixl_admin_roles r ON r.admin_id=a.admin_id", "r.scope_id", "login",
		"login,role,status,created_at,invite_until,a.admin_id AS admin_id"},
	"audit":      {"ixl_audit", "scope_id", "created_at", "created_at,actor,operation,resource,result,correlation_id,audit_id,changes AS differences"},
	"migrations": {"ixl_ddl_steps", "", "started_at", "started_at,object_key,object_name,status,error_code,plan_id,step_no,finished_at"},
	"scopes":     {"ixl_scopes", "", "scope_key", "scope_id,scope_key,tenant_id,status"},
}

func (a admRequest) list() (M, error) {
	view := admText(a.body["view"])
	spec, found := admViews[view]
	if !found {
		return nil, fault(404, "view")
	}
	if view == "access" || view == "scopes" || view == "credentials" {
		a.require("Admin", view == "scopes")
	}
	columns := []string{}
	expressions := regexp.MustCompile("[(][^()]*[)]").ReplaceAllString(spec.projection, "")
	for _, expr := range strings.Split(expressions, ",") {
		parts := strings.Fields(expr)
		columns = append(columns, parts[len(parts)-1])
	}
	page, order := num(a.body["page"]), admText(a.body["sort"])
	if order == "" {
		order = spec.order
	}
	admCheck(slices.Contains(columns, order) && page >= 0 && page <= 100000000, "invalid")
	filters := obj(a.body["filters"])
	for _, value := range filters {
		_, ok := value.(string)
		admCheck(ok && utf8.RuneCountInString(str(value)) <= 256, "filters")
	}
	query := "SELECT * FROM (SELECT " + spec.projection + " FROM " + spec.table
	args := []any{}
	if spec.scope != "" {
		query += " WHERE " + spec.scope + "=?"
		args = append(args, a.scope)
	}
	query += ") AS v WHERE 1=1"
	if channel := admText(filters["channel"]); channel != "" && slices.Contains(columns, "connection_id") && !slices.Contains(columns, "channel") {
		matches, err := rows(a.db, "SELECT connection_id FROM ixl_connections WHERE scope_id=? AND channel=?", a.scope, channel)
		if err != nil {
			return nil, err
		}
		if len(matches) == 0 {
			return M{"columns": columns, "rows": []M{}, "more": false}, nil
		}
		query += " AND v.connection_id IN (?" + strings.Repeat(",?", len(matches)-1) + ")"
		for _, row := range matches {
			args = append(args, row["connection_id"])
		}
	}
	for _, name := range columns {
		if term := admText(filters[name]); term != "" {
			query += " AND v." + name + "=?"
			args = append(args, term)
		}
	}
	if slices.Contains(columns, "created_at") {
		for name, op := range map[string]string{"from": ">=", "to": "<"} {
			if value := admText(filters[name]); value != "" {
				stamp, err := time.Parse(time.RFC3339Nano, value)
				admCheck(err == nil, "filters")
				query += " AND v.created_at" + op + "?"
				args = append(args, stamp.UTC().Format("2006-01-02 15:04:05.000000"))
			}
		}
	}
	query += " ORDER BY v." + order
	if !yes(a.body["asc"]) {
		query += " DESC"
	}
	skip := []string{order, "fields", "record_filter", "masks", "result", "cdc_position", "destination", "callback",
		"differences", "topic_arn", "queue_url", "inbound_queue_url", "sns_dlq", "sqs_dlq"}
	for _, name := range columns {
		if !slices.Contains(skip, name) {
			query += ",v." + name
		}
	}
	if mysql40(){
		query=strings.TrimPrefix(query,"SELECT * FROM (")
		query=strings.Replace(query,") AS v WHERE 1=1"," HAVING 1=1",1)
		query=strings.ReplaceAll(query,"v.","")
	}
	list, err := rows(a.db, query+" LIMIT "+str(page*30)+",31", args...)
	if err != nil {
		return nil, err
	}
	more := len(list) > 30
	if more {
		list = list[:30]
	}
	if view == "access" {
		columns = slices.Insert(columns, 4, "sessions")
	}
	if len(list) > 0 && (view == "connections" || view == "access") {
		if err := a.extendRows(list, view == "connections"); err != nil {
			return nil, err
		}
	}
	if list == nil {
		list = []M{}
	}
	return M{"columns": columns, "rows": list, "more": more}, nil
}

func (a admRequest) extendRows(items []M, network bool) error {
	placeholders := "(?" + strings.Repeat(",?", len(items)-1) + ")"
	ids := []any{}
	if network {
		groups := map[string][]string{}
		ids = append(ids, a.scope)
		for _, row := range items {
			ids = append(ids, row["connection_id"])
			groups[str(row["connection_id"])] = []string{}
		}
		result, err := rows(a.db, `SELECT connection_id,network FROM ixl_connection_networks WHERE scope_id=?
            AND connection_id IN `+placeholders+" ORDER BY connection_id,network", ids...)
		if err != nil {
			return err
		}
		for _, row := range result {
			id := str(row["connection_id"])
			groups[id] = append(groups[id], str(row["network"]))
		}
		for _, row := range items {
			row["allowed_ips"] = groups[str(row["connection_id"])]
		}
		return nil
	}
	for _, row := range items {
		ids = append(ids, row["admin_id"])
	}
	results, err := rows(a.db, "SELECT admin_id,COUNT(*) AS total FROM ixl_sessions WHERE admin_id IN "+
		placeholders+" AND expires_at>UTC_TIMESTAMP(6) GROUP BY admin_id", ids...)
	if err != nil {
		return err
	}
	counts := map[string]int{}
	for _, row := range results {
		counts[str(row["admin_id"])] = num(row["total"])
	}
	for _, row := range items {
		row["sessions"] = counts[str(row["admin_id"])]
	}
	return nil
}
