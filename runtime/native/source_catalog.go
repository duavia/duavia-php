package main

import (
	"regexp"
	"slices"
	"strings"
)

func lowerKeys(row M) M {
	out := M{}
	for k, v := range row {
		out[strings.ToLower(k)] = v
	}
	return out
}

var dimensions = regexp.MustCompile(`\d+`)

func normalizeColumn(r M) M {
	raw := strings.ToLower(str(r["declaration"]))
	base, _, _ := strings.Cut(raw, "(")
	if base == "" {
		base = "text"
	}
	kind := strings.Fields(base)[0]
	if name := map[string]string{"int2": "smallint", "int4": "int", "int8": "bigint", "integer": "bigint", "number": "decimal", "numeric": "decimal", "varchar2": "varchar", "nvarchar2": "varchar", "nvarchar": "varchar", "character": "varchar", "clob": "text", "datetime2": "datetime", "datetimeoffset": "timestamp", "timestamptz": "timestamp", "nchar": "char", "bool": "bit", "boolean": "bit"}[kind]; name != "" {
		kind = name
	}
	dims := dimensions.FindAllString(raw, -1)
	if kind == "varchar" || kind == "char" || kind == "text" || strings.HasSuffix(kind, "text") {
		if num(r["length"]) < 1 {
			length := map[string]int{"tinytext": 255, "text": 65535, "mediumtext": 16777215, "longtext": 4294967295}[kind]
			if len(dims) > 0 {
				length = num(dims[0])
			}
			if length == 0 {
				length = 2147483647
			}
			r["length"] = length
		}
	}
	if kind == "decimal" && r["prec"] == nil && len(dims) > 0 {
		r["prec"] = num(dims[0])
		r["scale"] = 0
		if len(dims) > 1 {
			r["scale"] = num(dims[1])
		}
	}
	if (kind == "datetime" || kind == "timestamp") && r["fraction"] == nil {
		r["fraction"] = 0
		if len(dims) > 0 {
			r["fraction"] = num(dims[0])
		}
	}
	if kind == "bit" && len(dims) == 0 {
		raw = "bit(1)"
	}
	r["type"] = kind
	r["sqlType"] = raw
	r["defaultValue"] = r["defaultvalue"]
	r["autoIncrement"] = yes(r["autoincrement"])
	delete(r, "declaration")
	delete(r, "defaultvalue")
	delete(r, "autoincrement")
	return r
}
func mysqlSourceTables(db DB,internal bool) ([]M, error) {
	result := []M{}
	version, e := mysqlSourceVersion(db, internal)
	if e != nil {
		return nil, e
	}
	byName := map[string]M{}
	columnQuery := "SHOW COLUMNS FROM "
	if version.atLeast(4, 1, 0) {
		columnQuery = "SHOW FULL COLUMNS FROM "
	}
	data, e := rows(db, "SHOW TABLE STATUS")
	if e != nil {
		return nil, e
	}
	for _, record := range data {
		r := lowerKeys(record)
		name := str(r["name"])
		engine := str(r["engine"])
		if engine == "" {
			engine = str(r["type"])
		}
		if !validTable(name) || engine == "" || r["comment"] == "SEQUENCE" || internal && !strings.EqualFold(engine,"InnoDB") {
			continue
		}
		t := tableInfo(name, engine)
		t["readOnly"] = !strings.EqualFold(engine, "InnoDB")
		cols, e := rows(db, columnQuery+quoted(name))
		if e != nil {
			return nil, e
		}
		for _, record := range cols {
			c := lowerKeys(record)
			addColumn(t, normalizeColumn(M{"name": c["field"], "declaration": c["type"], "nullable": c["null"], "extra": c["extra"], "defaultvalue": c["default"], "collationName": c["collation"]}))
		}
		indexes, e := rows(db, "SHOW INDEX FROM "+quoted(name))
		if e != nil {
			return nil, e
		}
		for _, record := range indexes {
			i := lowerKeys(record)
			indexInfo(t, str(i["key_name"]), i["column_name"], !yes(i["non_unique"]), i["sub_part"] != nil || i["visible"] == "NO" || i["ignored"] == "YES")
		}
		if !version.atLeast(5, 1, 10) && !yes(t["readOnly"]) {
			if e = mysqlLegacyReferences(db, t, version.schema); e != nil {
				return nil, e
			}
		}
		byName[name] = t
		result = append(result, t)
	}
	if version.atLeast(5, 1, 10) {
		if e = sourceReferences(db, "mysql", byName); e != nil {
			return nil, e
		}
	}
	if version.atLeast(5, 0, 10) {
		if e = sourceTriggerList(db, "mysql", byName); e != nil {
			return nil, e
		}
	}
	slices.SortFunc(result, func(a, b M) int { return strings.Compare(str(a["name"]), str(b["name"])) })
	return result, nil
}
func sqliteTables(db DB) ([]M, error) {
	data, e := rows(db, "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
	if e != nil {
		return nil, e
	}
	tables := []M{}
	for _, r := range data {
		name := str(r["name"])
		if !validTable(name) || strings.HasPrefix(name, "sqlite_") {
			continue
		}
		t := tableInfo(name, "SQLite")
		cols, e := rows(db, "PRAGMA table_xinfo("+quoted(name)+")")
		if e != nil {
			return nil, e
		}
		pk := map[int]any{}
		for _, c := range cols {
			if num(c["pk"]) != 0 {
				pk[num(c["pk"])] = c["name"]
			}
			addColumn(t, normalizeColumn(M{"name": c["name"], "declaration": c["type"], "nullable": !yes(c["notnull"]) && num(c["pk"]) == 0, "defaultvalue": c["dflt_value"], "generated": num(c["hidden"]) != 0, "autoincrement": num(c["pk"]) == 1 && strings.EqualFold(str(c["type"]), "integer")}))
		}
		for i := 1; i <= len(pk); i++ {
			indexInfo(t, "PRIMARY", pk[i], true, false)
		}
		indexes, e := rows(db, "PRAGMA index_list("+quoted(name)+")")
		if e != nil {
			return nil, e
		}
		for _, i := range indexes {
			if i["origin"] == "pk" {
				continue
			}
			keys, e := rows(db, "SELECT name FROM pragma_index_info(?) ORDER BY seqno", i["name"])
			if e != nil {
				return nil, e
			}
			for _, k := range keys {
				indexInfo(t, str(i["name"]), k["name"], yes(i["unique"]), yes(i["partial"]))
			}
		}
		tables = append(tables, t)
	}
	if e = sqliteLinks(db, tables); e != nil {
		return nil, e
	}
	return tables, nil
}
