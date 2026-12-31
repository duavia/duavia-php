package main

import (
	"database/sql"
	"maps"
	"slices"
)

const admReconciliationSummary = `SELECT r.run_id,r.connection_id,r.object_key,r.path,r.status,r.issue,r.created_at,r.updated_at,
    r.partner_count,r.local_count,r.equal_count,r.changed_count,c.connection_key`
const admReconciliationWhere = ` FROM ixl_reconciliations r JOIN ixl_connections c USING(scope_id,connection_id)
    WHERE r.scope_id=?`

func (a admRequest) reconciliationRead() (M, error) {
	if a.action == "reconciliationResults" {
		var result M
		err := transaction(a.SQL, func(tx *sql.Tx) (err error) {
			a.db = tx
			result, err = a.reconciliationResults()
			return err
		})
		return result, err
	}
	options, err := rows(a.db, `SELECT p.connection_id,p.object_key,c.connection_key,c.destination,p.fields
        FROM ixl_permissions p JOIN ixl_connections c USING(scope_id,connection_id)
        JOIN ixl_objects o USING(object_key)
        WHERE p.scope_id=? AND p.direction='inbound' AND p.operation='read'
        AND c.status='active' AND c.channel='https' AND c.destination IS NOT NULL AND o.status='active'
        ORDER BY c.connection_key,p.object_key`, a.scope)
	if err != nil {
		return nil, err
	}
	pairs := []M{}
	for _, row := range options {
		if slices.Contains(apiStrings(decode(row["fields"])), "id") {
			delete(row, "fields")
			pairs = append(pairs, row)
		}
	}
	runs, err := rows(a.db, admReconciliationSummary+admReconciliationWhere+" ORDER BY r.created_at DESC,r.run_id", a.scope)
	return M{"pairs": pairs, "runs": runs}, err
}

func (a admRequest) reconciliationStart() (M, error) {
	id, key, path := admText(a.body["connection_id"]), admText(a.body["object_key"]), admText(a.body["path"])
	admCheck(len(a.body) == 3 && apiID(id, 96) && apiID(key, 48) && apiID(path, 1024), "invalid-document")
	admCheck(admPath(path, false), "invalid-path")
	if !a.running() || a.health()["disk"] == "critical" {
		return nil, fault(503, "unavailable")
	}
	config, err := admCompareAccess(a.db, a.scope, id, key)
	if err != nil {
		return nil, err
	}
	_, secret, err := a.workerSecret(M{"scope_id": a.scope, "connection_id": id}, "outbound")
	if err != nil {
		return nil, err
	}
	admCheck(secret != "", "outbound-credential")
	prev, err := one(a.db, `SELECT run_id,status FROM ixl_reconciliations WHERE scope_id=? AND connection_id=?
        AND object_key=? FOR UPDATE`, a.scope, id, key)
	if err != nil {
		return nil, err
	}
	if prev != nil {
		if prev["status"] == "partner" || prev["status"] == "local" {
			return nil, fault(409, "conflict")
		}
		if err = exec(a.db, "DELETE FROM ixl_reconciliations WHERE run_id=?", prev["run_id"]); err != nil {
			return nil, err
		}
	}
	run := token()
	err = exec(a.db, `INSERT INTO ixl_reconciliations(run_id,scope_id,connection_id,object_key,path,contract,status)
        VALUES(?,?,?,?,?,?,'partner')`, run, a.scope, id, key, path, config.contract)
	return M{"run_id": run, "connection_id": id}, err
}

func (a admRequest) reconciliationResults() (M, error) {
	id, after := admText(a.body["run_id"]), admText(a.body["after"])
	admCheck(apiSubset(slices.Collect(maps.Keys(a.body)), []string{"run_id", "after", "external_id"}) &&
		apiID(id, 96) && (a.body["after"] == nil || apiID(after, 160)), "invalid-document")
	run, err := one(a.db, admReconciliationSummary+",r.contract"+admReconciliationWhere+" AND r.run_id=?", a.scope, id)
	if err != nil {
		return nil, err
	}
	if run == nil {
		return nil, fault(404, "not-found")
	}
	signature := run["contract"]
	delete(run, "contract")
	items := []M{}
	if run["status"] == "completed" {
		config, err := admCompareAccess(a.db, a.scope, str(run["connection_id"]), str(run["object_key"]))
		if err != nil {
			return nil, err
		}
		admCheck(signature == config.contract, "reconciliation-changed")
		if alias, ok := a.body["external_id"]; ok {
			admCheck(apiID(alias, 160), "invalid-id")
			return a.proposal(run, str(alias), config)
		}
		items, err = rows(a.db, `SELECT external_id,reason,changed_fields FROM ixl_reconciliation_rows
            WHERE run_id=? AND external_id>? ORDER BY external_id LIMIT 31`, id, after)
		if err != nil {
			return nil, err
		}
		for _, item := range items {
			item["changed_fields"] = apiStrings(decode(item["changed_fields"]))
		}
	}
	return M{"run": run, "rows": items[:min(30, len(items))], "more": len(items) > 30}, nil
}

func (a admRequest) proposal(run M, alias string, config admComparison) (M, error) {
	if !a.running() {
		return nil, fault(503, "unavailable")
	}
	diff, err := one(a.db, `SELECT reason,changed_fields FROM ixl_reconciliation_rows
        WHERE run_id=? AND external_id=?`, run["run_id"], alias)
	if err != nil {
		return nil, err
	}
	fields := config.fields
	switch diff["reason"] {
	case "different":
		fields = apiIntersection(fields, apiStrings(decode(diff["changed_fields"])))
	case "partnerMissing":
	default:
		return nil, fault(404, "not-found")
	}
	data, err := apiRead(a.db, a.scope, str(run["connection_id"]), str(run["object_key"]), config.definition, fields, alias)
	if err != nil {
		return nil, err
	}
	proposal := M{}
	for name, value := range data {
		proposal[name] = jsonText(value)
	}
	return M{"proposal": proposal}, nil
}
