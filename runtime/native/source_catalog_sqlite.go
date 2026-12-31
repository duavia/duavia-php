package main

import (
	"regexp"
	"slices"
	"strings"
)

func sqliteColumnName(table M, name string) string {
	for _, raw := range arr(table["columns"]) {
		column := str(obj(raw)["name"])
		if strings.EqualFold(column, name) {
			return column
		}
	}
	return name
}

func sqliteLinks(db DB, tables []M) error {
	lookup := map[string]M{}
	for _, t := range tables {
		lookup[strings.ToLower(str(t["name"]))] = t
	}
	for _, t := range tables {
		keys, err := rows(db, "PRAGMA main.foreign_key_list("+quoted(t["name"])+")")
		if err != nil {
			return err
		}
		slices.SortFunc(keys, func(a, b M) int {
			if order := num(a["id"]) - num(b["id"]); order != 0 {
				return order
			}
			return num(a["seq"]) - num(b["seq"])
		})
		for _, k := range keys {
			name := str(k["table"])
			target := lookup[strings.ToLower(name)]
			ref := str(k["to"])
			if target != nil {
				name = str(target["name"])
				if ref == "" {
					pk := apiStrings(infoNamed(target["indexes"], "PRIMARY")["columns"])
					if n := num(k["seq"]); n >= 0 && n < len(pk) {
						ref = pk[n]
					}
				} else {
					ref = sqliteColumnName(target, ref)
				}
			}
			foreignInfo(t, M{"name": "fk_" + str(k["id"]), "col": sqliteColumnName(t, str(k["from"])), "target": name,
				"ref": ref, "onUpdate": sourceAction(k["on_update"]), "onDelete": sourceAction(k["on_delete"]),
				"localSchema": target != nil && ref != ""})
		}
	}
	items, err := rows(db, "SELECT tbl_name,name,sql FROM main.sqlite_schema WHERE type='trigger' ORDER BY tbl_name,name")
	if err != nil {
		return err
	}
	pattern := regexp.MustCompile(`(?s)/\*.*?\*/|--[^\n]*|"(""|[^"])*"|'(''|[^'])*'|\x60[^\x60]*\x60|\[[^\]]*\]|[A-Za-z_][A-Za-z0-9_]*`)
	for _, r := range items {
		t := lookup[strings.ToLower(str(r["tbl_name"]))]
		if t == nil {
			continue
		}
		timing := "BEFORE"
	words:
		for _, word := range pattern.FindAllString(strings.ToUpper(str(r["sql"])), -1) {
			switch word {
			case "AFTER", "BEFORE":
				timing = word
			case "INSTEAD":
				timing = "INSTEAD OF"
			case "INSERT", "DELETE", "UPDATE":
				sourceTrigger(t, str(r["name"]), word, timing)
				break words
			}
		}
	}
	return nil
}
