package main

import (
	"regexp"
	"strings"
)

var syntaxName = regexp.MustCompile(`^[a-zA-Z][a-zA-Z0-9_]{0,63}$`)
var syntaxKey = regexp.MustCompile(`^[a-z][a-z0-9_]{0,37}$`)

func identifier(v any) string {
	name := str(v)
	if !syntaxName.MatchString(name) {
		fail(422, "invalid-name")
	}
	return name
}
func quoted(v any) string { return "`" + identifier(v) + "`" }
func validTable(v any) bool {
	return syntaxName.MatchString(str(v)) && !strings.HasPrefix(strings.ToLower(str(v)), "ixl_")
}
func tableInfo(name, engine string) M {
	return M{"name": name, "engine": engine, "columns": []M{}, "indexes": []M{}, "foreignKeys": []M{}, "triggers": []M{}}
}
func addInfo(t M, group string, value M) { t[group] = append(t[group].([]M), value) }
func addColumn(t M, c M) {
	if !syntaxName.MatchString(str(c["name"])) {
		return
	}
	delete(c, "tbl")
	extra := str(c["extra"])
	delete(c, "extra")
	c["generated"] = strings.Contains(extra, " GENERATED") || yes(c["generated"])
	c["autoIncrement"] = strings.Contains(extra, "auto_increment") || yes(c["autoIncrement"])
	c["nullable"] = yes(c["nullable"])
	if prec, ok := c["prec"]; ok {
		c["precision"] = prec
		delete(c, "prec")
	}
	addInfo(t, "columns", c)
}
func indexInfo(t M, k string, column any, unique, partial bool) {
	list := t["indexes"].([]M)
	if len(list) == 0 || list[len(list)-1]["name"] != k {
		list = append(list, M{"columns": []string{}, "name": k, "unique": unique})
		t["indexes"] = list
	}
	index := list[len(list)-1]
	if column != nil {
		index["columns"] = append(index["columns"].([]string), str(column))
	}
	if partial || column == nil {
		index["partial"] = true
	}
}
func foreignInfo(t M, d M) {
	group := t["foreignKeys"].([]M)
	if len(group) == 0 || group[len(group)-1]["name"] != d["name"] {
		group = append(group, M{"name": d["name"], "target": d["target"], "local": yes(d["localSchema"]), "localSchema": yes(d["localSchema"]), "onUpdate": d["onUpdate"], "onDelete": d["onDelete"], "columns": []string{}, "references": []string{}})
		t["foreignKeys"] = group
	}
	f := group[len(group)-1]
	f["columns"] = append(f["columns"].([]string), str(d["col"]))
	f["references"] = append(f["references"].([]string), str(d["ref"]))
}
func metadata(tables []M, driver string) M {
	return M{"tables": tables, "dialect": driver, "repeatableRead": true}
}
func (s *Server) catalog(db DB) (M, error) {
	records, e := rows(db, "SELECT TABLE_NAME AS name,ENGINE AS engine FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE() AND TABLE_TYPE='BASE TABLE' ORDER BY TABLE_NAME")
	if e != nil {
		return nil, e
	}
	tables := []M{}
	byName := map[string]M{}
	for _, r := range records {
		name := str(r["name"])
		if validTable(name) {
			byName[name] = tableInfo(name, str(r["engine"]))
			tables = append(tables, byName[name])
		}
	}
	queries := []string{
		`SELECT TABLE_NAME AS tbl,COLUMN_NAME AS name,DATA_TYPE AS type,COLUMN_TYPE AS sqlType,IS_NULLABLE AS nullable,
 CHARACTER_MAXIMUM_LENGTH AS length,NUMERIC_PRECISION AS prec,NUMERIC_SCALE AS scale,COLUMN_DEFAULT AS defaultValue,
 EXTRA AS extra,COLLATION_NAME AS collationName,DATETIME_PRECISION AS fraction
 FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE() ORDER BY TABLE_NAME,ORDINAL_POSITION`,
		`SELECT TABLE_NAME AS tbl,INDEX_NAME AS name,NON_UNIQUE AS nonunique,COLUMN_NAME AS col,SUB_PART AS prefixLength,IS_VISIBLE AS visibility
 FROM information_schema.STATISTICS WHERE TABLE_SCHEMA=DATABASE() ORDER BY TABLE_NAME,INDEX_NAME,SEQ_IN_INDEX`,
		`SELECT k.TABLE_NAME AS tbl,k.CONSTRAINT_NAME AS name,k.COLUMN_NAME AS col,k.REFERENCED_TABLE_NAME AS target,
 k.REFERENCED_COLUMN_NAME AS ref,r.UPDATE_RULE AS onUpdate,r.DELETE_RULE AS onDelete,k.REFERENCED_TABLE_SCHEMA=DATABASE() AS localSchema
 FROM information_schema.KEY_COLUMN_USAGE k JOIN information_schema.REFERENTIAL_CONSTRAINTS r
 ON r.CONSTRAINT_SCHEMA=k.CONSTRAINT_SCHEMA AND r.CONSTRAINT_NAME=k.CONSTRAINT_NAME AND r.TABLE_NAME=k.TABLE_NAME
 WHERE k.TABLE_SCHEMA=DATABASE() ORDER BY k.TABLE_NAME,k.CONSTRAINT_NAME,k.ORDINAL_POSITION`,
		`SELECT EVENT_OBJECT_TABLE AS tbl,TRIGGER_NAME AS name,EVENT_MANIPULATION AS eventName,ACTION_TIMING AS timing,ACTION_ORDER AS sequenceNo
 FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA=DATABASE() ORDER BY EVENT_OBJECT_TABLE,ACTION_TIMING,EVENT_MANIPULATION,ACTION_ORDER`,
	}
	for group, q := range queries {
		data, e := rows(db, q)
		if e != nil {
			return nil, e
		}
		for _, r := range data {
			t := byName[str(r["tbl"])]
			if t == nil {
				continue
			}
			switch group {
			case 0:
				addColumn(t, r)
			case 1:
				indexInfo(t, str(r["name"]), r["col"], !yes(r["nonunique"]), r["prefixLength"] != nil || r["visibility"] != "YES")
			case 2:
				foreignInfo(t, r)
			case 3:
				addInfo(t, "triggers", M{"name": r["name"], "timing": r["timing"], "event": r["eventName"], "position": r["sequenceNo"]})
			}
		}
	}
	return metadata(tables, "mysql"), nil
}
