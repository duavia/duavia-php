package main

import (
	"maps"
	"slices"
	"strings"
)

var admImpactTypes = strings.Fields("tinyint smallint mediumint int bigint char varchar tinytext text mediumtext longtext decimal bit date datetime timestamp")
var admTextLengths = map[string]int{"tinytext": 255, "text": 65535, "mediumtext": 16777215, "longtext": 4294967295}

func admImpactOptions(metadata M) M {
	tables := []M{}
	for _, record := range arr(metadata["tables"]) {
		table, columns := obj(record), []M{}
		for _, raw := range arr(table["columns"]) {
			column := M{}
			for _, key := range []string{"name", "type", "sqlType", "nullable", "length", "precision", "scale", "fraction"} {
				column[key] = obj(raw)[key]
			}
			columns = append(columns, column)
		}
		tables = append(tables, M{"name": table["name"], "columns": columns})
	}
	return M{"types": admImpactTypes, "tables": tables}
}

func admCandidate(column, body M) M {
	if body["change"] != "type" {
		return column
	}
	spec := obj(body["next"])
	kind := admText(spec["type"])
	admCheck(slices.Contains(admImpactTypes, kind), "invalid-fields")
	proposal := maps.Clone(column)
	proposal["type"] = kind
	size := func(key string, min, max int) int {
		admCheck(admNumber(spec[key], min, max), "invalid-fields")
		proposal[key] = num(spec[key])
		return num(spec[key])
	}
	sqlType := kind
	switch kind {
	case "bit":
		sqlType = "bit(1)"
	case "char", "varchar":
		sqlType += "(" + str(size("length", 1, 4294967295)) + ")"
	case "decimal":
		precision := size("precision", 1, 1000)
		sqlType += "(" + str(precision) + "," + str(size("scale", 0, precision)) + ")"
	case "timestamp", "datetime":
		sqlType += "(" + str(size("fraction", 0, 6)) + ")"
	default:
		if sizes[kind] != 0 && spec["unsigned"] == true {
			sqlType += " unsigned"
		}
		if length := admTextLengths[kind]; length > 0 {
			proposal["length"] = length
		}
	}
	proposal["sqlType"] = sqlType
	return proposal
}

type admImpact struct {
	shape                *shape
	result               M
	fields               M
	structural, required bool
	connections          []M
}

func (a admRequest) impact() (any, error) {
	raw, err := a.open(a.read("metadata"))
	if err != nil {
		return nil, err
	}
	metadata := obj(decode(raw))
	if a.action == "impactOptions" {
		return admImpactOptions(metadata), nil
	}
	table, change := identifier(a.body["table"]), admText(a.body["change"])
	admCheck(slices.Contains([]string{"dropTable", "dropColumn", "renameTable", "renameColumn", "allowNull", "requireValue", "type"}, change), "invalid-fields")
	source := infoNamed(metadata["tables"], table)
	admCheck(source != nil, "invalid-source")
	column, candidate := "", M{}
	if change != "dropTable" && change != "renameTable" {
		column = identifier(a.body["column"])
		current := infoNamed(source["columns"], column)
		admCheck(current != nil, "invalid-source")
		candidate = admCandidate(current, a.body)
	}
	rows, err := rows(a.db, "SELECT definition,status FROM ixl_objects WHERE definition IS NOT NULL ORDER BY object_key")
	if err != nil {
		return nil, err
	}
	affected := map[string]*admImpact{}
	keys := []string{}
	for _, row := range rows {
		shape := shapeOf(obj(decode(row["definition"])))
		item := admDescribe(shape, table, column, change, candidate)
		if item == nil {
			continue
		}
		item.result["state"] = row["status"]
		affected[shape.key] = item
		keys = append(keys, shape.key)
	}
	if len(keys) > 0 {
		if err := admImpactRoutes(a.db, keys, affected); err != nil {
			return nil, err
		}
	}
	results := []M{}
	for _, key := range keys {
		item := affected[key]
		item.result["connections"] = item.connections
		results = append(results, item.result)
	}
	return M{"objects": results, "proposed": candidate["sqlType"]}, nil
}
