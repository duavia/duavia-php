package main

import (
	"database/sql"
	"strings"
)

type admGrants map[string]map[string]bool

func admPrivileges(db DB) (admGrants, error) {
	user, err := one(db, "SELECT CURRENT_USER() AS account")
	if err != nil {
		return nil, err
	}
	account := str(user["account"])
	at := strings.LastIndexByte(account, '@')
	if at < 1 {
		return nil, fault(422, "invalid-credentials")
	}
	principals := []any{"'" + account[:at] + "'@'" + account[at+1:] + "'"}
	roles, err := rows(db, "SELECT ROLE_NAME AS name,ROLE_HOST AS host FROM information_schema.ENABLED_ROLES")
	if err != nil {
		return nil, err
	}
	for _, role := range roles {
		principals = append(principals, "'"+str(role["name"])+"'@'"+str(role["host"])+"'")
	}
	grants := admGrants{}
	for _, query := range []string{
		"SELECT '*' AS tbl,PRIVILEGE_TYPE AS privilege_name FROM information_schema.USER_PRIVILEGES WHERE 1=1",
		"SELECT '*' AS tbl,PRIVILEGE_TYPE AS privilege_name FROM information_schema.SCHEMA_PRIVILEGES WHERE TABLE_SCHEMA=DATABASE()",
		"SELECT TABLE_NAME AS tbl,PRIVILEGE_TYPE AS privilege_name FROM information_schema.TABLE_PRIVILEGES WHERE TABLE_SCHEMA=DATABASE()",
	} {
		entries, err := rows(db, query+" AND GRANTEE IN (?"+strings.Repeat(",?", len(principals)-1)+")", principals...)
		if err != nil {
			return nil, err
		}
		for _, entry := range entries {
			key := str(entry["tbl"])
			if grants[key] == nil {
				grants[key] = map[string]bool{}
			}
			grants[key][str(entry["privilege_name"])] = true
		}
	}
	return grants, nil
}

func (rights admGrants) check(table string, privileges ...string) {
	for _, privilege := range privileges {
		admCheck(rights["*"][privilege] || rights[table][privilege], "grant-"+table+"-"+strings.ToLower(privilege))
	}
}

func admAccess(runtime, dml DB, external bool) error {
	app, err := admPrivileges(runtime)
	if err != nil {
		return err
	}
	write, err := admPrivileges(dml)
	if err != nil {
		return err
	}
	app.check("ixl_scopes", "SELECT")
	app.check("ixl_connection_networks", "SELECT", "INSERT", "DELETE")
	app.check("ixl_outbox", "SELECT", "UPDATE")
	app.check("ixl_initial_exports", "SELECT", "INSERT")
	for _, table := range []string{"ixl_ip_limits", "ixl_rest_mappings", "ixl_connector_ids", "ixl_reconciliations", "ixl_reconciliation_rows", "ixl_source_cdc"} {
		app.check(table, "SELECT", "INSERT", "UPDATE", "DELETE")
	}
	for _, table := range []string{"ixl_cdc_offsets", "ixl_inbox", "ixl_business_routes", "ixl_business_reviews"} {
		app.check(table, "SELECT", "INSERT", "UPDATE")
	}
	write.check("ixl_business_routes", "SELECT")
	write.check("ixl_business_reviews", "SELECT", "INSERT")
	write.check("ixl_inbox", "SELECT", "UPDATE")
	write.check("ixl_write_context", "INSERT", "DELETE")
	write.check("ixl_identity_map", "SELECT", "INSERT")
	write.check("ixl_causality", "SELECT", "INSERT", "UPDATE")
	write.check("ixl_deliveries", "INSERT")
	if external {
		for _, role := range []admGrants{app, write} {
			role.check("ixl_source_rows", "SELECT", "INSERT", "UPDATE", "DELETE")
			role.check("ixl_outbox", "INSERT")
		}
	}
	return nil
}

func admPreflight(install DB, accounts map[string]*sql.DB, config M) (M, error) {
	server, err := one(install, `SELECT @@version AS release_name,@@log_bin AS binary_log,
        @@binlog_format AS bin_format,@@binlog_row_image AS row_image,@@server_id AS source_id,
        @@server_uuid AS source_uuid,@@global.transaction_isolation AS isolation_level,
        @@global.log_bin_trust_function_creators AS trusted_triggers`)
	if err != nil {
		return nil, err
	}
	admCheck(strings.HasPrefix(str(server["release_name"]), "8.4."), "mysql-8-4")
	admCheck(num(server["binary_log"]) == 1 && server["bin_format"] == "ROW" && server["row_image"] == "FULL", "binlog-settings")
	id := num(config["serverId"])
	admCheck(num(server["source_id"]) > 0 && num(server["source_id"]) != id, "replication-id")
	installer, err := admPrivileges(install)
	if err != nil {
		return nil, err
	}
	installer.check("*", "CREATE", "CREATE VIEW", "SHOW VIEW", "TRIGGER", "DROP")
	admCheck(num(server["trusted_triggers"]) == 1 || installer["*"]["SUPER"], "trigger-creation-disabled")
	for _, account := range accounts {
		source, err := one(account, "SELECT @@server_uuid AS source_uuid,DATABASE() AS source_db")
		if err != nil {
			return nil, err
		}
		admCheck(source["source_uuid"] == server["source_uuid"] && source["source_db"] == config["database"], "mysql-source")
	}
	cdc := accounts["cdc"]
	access, err := admPrivileges(cdc)
	if err != nil {
		return nil, err
	}
	access.check("*", "REPLICATION CLIENT", "REPLICATION SLAVE")
	offset, err := one(cdc, "SHOW BINARY LOG STATUS")
	if err != nil {
		return nil, err
	}
	admCheck(offset != nil, "binlog-disabled")
	replicas, err := rows(cdc, "SHOW REPLICAS")
	if err != nil {
		return nil, err
	}
	for _, row := range replicas {
		admCheck(num(row["Server_id"]) != id, "replication-id")
	}
	return server, nil
}
