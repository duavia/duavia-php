package main

func (a admRequest) audit(result, correlation string, changes any) error {
	label := a.action
	for _, key := range []string{"delivery_id", "object_key", "connection_id", "credential_id", "login", "scope_key", "connection_key", "request_id"} {
		if admMatches("[A-Za-z0-9._@+-]{1,128}", a.body[key]) {
			label = str(a.body[key])
			break
		}
	}
	return exec(a.db, `INSERT INTO ixl_audit(scope_id,actor,operation,resource,result,correlation_id,changes)
        VALUES(?,?,?,?,?,?,?)`, a.scope, a.actor["login"], a.action, label, result, correlation, changes)
}

func (a admRequest) snapshot(result M) (any, error) {
	id := func(key string) any {
		if result[key] != nil {
			return result[key]
		}
		return a.body[key]
	}
	key, conn := id("object_key"), id("connection_id")
	switch a.action {
	case "grant", "ungrant", "invite", "signout", "enable", "disable":
		return rows(a.db, `SELECT a.login,a.status,a.invite_until,r.role FROM ixl_admins a JOIN ixl_admin_roles r USING(admin_id)
            WHERE r.scope_id=? AND a.login=? ORDER BY r.role`, a.scope, id("login"))
	case "connection", "connectionState":
		row, err := one(a.db, `SELECT connection_key,channel,status,relay,topic_arn,queue_url,inbound_queue_url,sns_dlq,sqs_dlq
            FROM ixl_connections WHERE scope_id=? AND connection_id=?`, a.scope, conn)
		if err != nil || row == nil {
			return row, err
		}
		networks, err := rows(a.db, `SELECT network FROM ixl_connection_networks WHERE scope_id=? AND connection_id=?
            ORDER BY network`, a.scope, conn)
		row["allowed_ips"] = networks
		return row, err
	case "credential", "revoke":
		return one(a.db, `SELECT kind,status,valid_from,revoked_at FROM ixl_credentials
            WHERE scope_id=? AND credential_id=?`, a.scope, id("credential_id"))
	case "permission":
		return one(a.db, `SELECT object_key,operation,direction,fields,masks,record_filter IS NOT NULL AS filtered
            FROM ixl_permissions WHERE scope_id=? AND connection_id=? AND object_key=? AND direction=? AND operation=?`,
			a.scope, conn, key, id("direction"), id("operation"))
	case "saveSettings":
		return admSettings(a.db)
	case "scope":
		return one(a.db, "SELECT scope_key,status FROM ixl_scopes WHERE scope_id=?", id("tenant_id"))
	case "replay", "abandon":
		return one(a.db, "SELECT status,attempt_no,error_code FROM ixl_deliveries WHERE scope_id=? AND delivery_id=?", a.scope, id("delivery_id"))
	case "initialExport":
		return one(a.db, `SELECT object_key,connection_id,batch_id,request_id FROM ixl_initial_exports
            WHERE scope_id=? AND connection_id=? AND object_key=?`, a.scope, conn, key)
	case "businessSave":
		return one(a.db, "SELECT route_id,mode FROM ixl_business_routes WHERE scope_id=? AND object_key=? AND operation=?",
			a.scope, key, id("operation"))
	case "businessApprove", "businessReject":
		return one(a.db, "SELECT request_id,status,decided_by FROM ixl_business_reviews WHERE scope_id=? AND request_id=?", a.scope, id("request_id"))
	case "nativeCdcSave":
		return one(a.db, "SELECT configuration_id,driver FROM ixl_source_cdc WHERE slot=1")
	case "reconciliationStart":
		return one(a.db, "SELECT run_id,status FROM ixl_reconciliations WHERE scope_id=? AND connection_id=? AND object_key=?", a.scope, conn, key)
	case "pause", "resume", "reconcile":
		return M{"paused": a.exists("paused"), "reconcile": a.exists("reconcile")}, nil
	}
	return nil, nil
}
