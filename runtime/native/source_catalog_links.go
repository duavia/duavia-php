package main

import "strings"

var sourceForeign = map[string]string{
	"mysql": `SELECT k.TABLE_NAME AS tbl,k.CONSTRAINT_NAME AS fk,k.COLUMN_NAME AS col,k.REFERENCED_TABLE_NAME AS target_table,
        k.REFERENCED_COLUMN_NAME AS target_column,k.REFERENCED_TABLE_SCHEMA=DATABASE() AS same_schema,
        r.UPDATE_RULE AS update_rule,r.DELETE_RULE AS delete_rule
        FROM information_schema.KEY_COLUMN_USAGE k JOIN information_schema.REFERENTIAL_CONSTRAINTS r
        ON r.CONSTRAINT_SCHEMA=k.CONSTRAINT_SCHEMA AND r.CONSTRAINT_NAME=k.CONSTRAINT_NAME AND r.TABLE_NAME=k.TABLE_NAME
        WHERE k.TABLE_SCHEMA=DATABASE() ORDER BY k.TABLE_NAME,k.CONSTRAINT_NAME,k.ORDINAL_POSITION`,
	"postgresql": `SELECT parent.relname AS tbl,k.conname AS fk,a.attname AS col,b.attname AS target_column,
        child.relname AS target_table,child.relnamespace=parent.relnamespace AS same_schema,
        k.confupdtype AS update_rule,k.confdeltype AS delete_rule
        FROM pg_catalog.pg_constraint k
        JOIN pg_catalog.pg_class parent ON parent.oid=k.conrelid
        JOIN pg_catalog.pg_class child ON child.oid=k.confrelid
        CROSS JOIN LATERAL unnest(k.conkey,k.confkey) WITH ORDINALITY AS keypair(src,dest,pos)
        JOIN pg_catalog.pg_attribute a ON a.attrelid=parent.oid AND a.attnum=keypair.src
        JOIN pg_catalog.pg_attribute b ON b.attrelid=child.oid AND b.attnum=keypair.dest
        WHERE k.contype='f' AND parent.relnamespace=quote_ident(current_schema())::regnamespace
        ORDER BY parent.relname,k.conname,keypair.pos`,
	"sqlserver": `SELECT OBJECT_NAME(f.parent_object_id) AS tbl,f.name AS fk,COL_NAME(k.parent_object_id,k.parent_column_id) AS col,
        OBJECT_NAME(f.referenced_object_id) AS target_table,COL_NAME(k.referenced_object_id,k.referenced_column_id) AS target_column,
        CASE WHEN OBJECT_SCHEMA_NAME(f.referenced_object_id)=SCHEMA_NAME() THEN 1 ELSE 0 END AS same_schema,
        f.update_referential_action_desc AS update_rule,f.delete_referential_action_desc AS delete_rule
        FROM sys.foreign_keys f JOIN sys.foreign_key_columns k ON k.constraint_object_id=f.object_id
        WHERE OBJECT_SCHEMA_NAME(f.parent_object_id)=SCHEMA_NAME() AND f.is_disabled=0
        ORDER BY f.parent_object_id,f.object_id,k.constraint_column_id`,
	"oracle": `SELECT c.table_name AS tbl,c.constraint_name AS fk,k.column_name AS col,c.delete_rule,'NO ACTION' AS update_rule,
        p.table_name AS target_table,p.column_name AS target_column,CASE WHEN c.r_owner=USER THEN 1 ELSE 0 END AS same_schema
        FROM user_constraints c JOIN user_cons_columns k ON k.constraint_name=c.constraint_name
        JOIN all_cons_columns p ON p.owner=c.r_owner AND p.constraint_name=c.r_constraint_name AND p.position=k.position
        WHERE c.constraint_type='R' AND c.status='ENABLED' AND c.validated='VALIDATED'
        ORDER BY c.table_name,c.constraint_name,k.position`,
}

var sourceTriggers = map[string]string{
	"mysql": "SHOW TRIGGERS",
	"postgresql": `SELECT event_object_table AS tbl,trigger_name,event_manipulation AS event_name,action_timing AS timing_name
        FROM information_schema.triggers WHERE event_object_schema=current_schema()
        ORDER BY event_object_table,action_timing,event_manipulation,action_order,trigger_name`,
	"sqlserver": `SELECT OBJECT_NAME(t.parent_id) AS tbl,t.name AS trigger_name,e.type_desc AS event_name,
        CASE WHEN t.is_instead_of_trigger=1 THEN 'INSTEAD OF' ELSE 'AFTER' END AS timing_name
        FROM sys.triggers t JOIN sys.trigger_events e ON e.object_id=t.object_id
        WHERE t.parent_class=1 AND OBJECT_SCHEMA_NAME(t.parent_id)=SCHEMA_NAME() AND t.is_disabled=0
        ORDER BY t.parent_id,e.type_desc,e.is_first DESC,e.is_last,t.name`,
	"oracle": `SELECT table_name AS tbl,trigger_name,trigger_type AS timing_name,triggering_event AS event_name
        FROM user_triggers WHERE base_object_type='TABLE' AND status='ENABLED' AND table_owner=USER
        ORDER BY table_name,trigger_name`,
}

func sourceAction(value any) string {
	name := str(value)
	if action := map[string]string{"a": "NO ACTION", "c": "CASCADE", "r": "RESTRICT", "d": "SET DEFAULT", "n": "SET NULL"}[name]; action != "" {
		return action
	}
	return strings.ToUpper(strings.ReplaceAll(name, "_", " "))
}

func sourceReferences(db DB, driver string, tables map[string]M) error {
	keys, err := rows(db, sourceForeign[driver])
	if err != nil {
		return err
	}
	invalid := map[[2]string]bool{}
	for i, raw := range keys {
		r := lowerKeys(raw)
		keys[i] = r
		table, target := tables[str(r["tbl"])], tables[str(r["target_table"])]
		if table == nil || !validTable(r["target_table"]) || !syntaxName.MatchString(str(r["target_column"])) ||
			infoNamed(table["columns"], str(r["col"])) == nil ||
			yes(r["same_schema"]) && infoNamed(target["columns"], str(r["target_column"])) == nil {
			invalid[[2]string{str(r["tbl"]), str(r["fk"])}] = true
		}
	}
	for _, r := range keys {
		if invalid[[2]string{str(r["tbl"]), str(r["fk"])}] {
			continue
		}
		foreignInfo(tables[str(r["tbl"])], M{"name": r["fk"], "col": r["col"], "ref": r["target_column"],
			"target": r["target_table"], "localSchema": yes(r["same_schema"]),
			"onUpdate": sourceAction(r["update_rule"]), "onDelete": sourceAction(r["delete_rule"])})
	}
	return nil
}

func sourceTrigger(t M, name, event, timing string) {
	position := 1
	for _, item := range t["triggers"].([]M) {
		if item["event"] == event && item["timing"] == timing {
			position++
		}
	}
	addInfo(t, "triggers", M{"name": name, "event": event, "timing": timing, "position": position})
}

func sourceTriggerList(db DB, driver string, tables map[string]M) error {
	items, err := rows(db, sourceTriggers[driver])
	if err != nil {
		return err
	}
	for _, raw := range items {
		r := lowerKeys(raw)
		if driver == "mysql" {
			r["tbl"], r["trigger_name"], r["event_name"], r["timing_name"] = r["table"], r["trigger"], r["event"], r["timing"]
		}
		t := tables[str(r["tbl"])]
		if t == nil {
			continue
		}
		timing := str(r["timing_name"])
		if driver == "oracle" {
			timing, _, _ = strings.Cut(timing, " ")
		}
		for _, event := range strings.Split(str(r["event_name"]), " OR ") {
			sourceTrigger(t, str(r["trigger_name"]), strings.TrimSpace(event), timing)
		}
	}
	return nil
}
