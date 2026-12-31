package main

import (
	"maps"
	"slices"
	"strings"
)

var sizes = map[string]int{"tinyint": 8, "smallint": 16, "mediumint": 24, "int": 32, "bigint": 64}

func typeCompatible(f, c, before M) bool {
	kind := str(f["type"])
	sql := str(c["type"])
	if before["type"] != kind || before["source"] != f["source"] || before["mapping"] != nil {
		before = nil
	}
	preserve := func(key string, value any) any {
		if f[key] == nil {
			f[key] = before[key]
		}
		if f[key] == nil {
			f[key] = value
		}
		return f[key]
	}
	limit := func(key string, minimum int) bool {
		v := preserve(key, c[key])
		return v != nil && num(v) >= minimum && num(v) <= num(c[key])
	}
	switch kind {
	case "string":
		return slices.Contains([]string{"varchar", "char", "tinytext", "text", "mediumtext", "longtext"}, sql) && limit("length", 1)
	case "integer":
		unsigned := strings.Contains(str(c["sqlType"]), "unsigned")
		storage := sizes[sql]
		bits := num(preserve("bits", storage))
		positive := yes(preserve("unsigned", unsigned))
		return slices.Contains([]int{8, 16, 24, 32, 64}, bits) && ((unsigned == positive && storage >= bits) || (positive && bits < storage))
	case "decimal":
		return sql == "decimal" && str(preserve("scale", c["scale"])) == str(c["scale"]) && (c["precision"] == nil && f["precision"] == nil || limit("precision", 1))
	case "boolean":
		return c["sqlType"] == "bit(1)" || strings.HasPrefix(str(c["sqlType"]), "tinyint(1)")
	case "date":
		return sql == "date" || sql == "datetime"
	case "datetime":
		return (sql == "datetime" || sql == "timestamp") && yes(preserve("instant", sql == "timestamp")) == (sql == "timestamp") && limit("fraction", 0)
	default:
		return false
	}
}
func infoNamed(set any, name string) M {
	for _, item := range arr(set) {
		if obj(item)["name"] == name {
			return obj(item)
		}
	}
	return nil
}
func uniqueIndex(table M, columns []string) bool {
	for _, item := range arr(table["indexes"]) {
		idx := obj(item)
		if yes(idx["unique"]) && !yes(idx["partial"]) && slices.Equal(apiStrings(idx["columns"]), columns) {
			return true
		}
	}
	return false
}
func (s *shape) validate(metadata, previous, source M) []M {
	selected := []M{}
	tables := map[string]M{}
	for _, name := range s.tables {
		table := infoNamed(metadata["tables"], name)
		admCheck(table != nil && (source != nil || table["engine"] == "InnoDB"), "missing-table-"+name)
		selected = append(selected, table)
		tables[name] = table
	}
	column := func(table, key string) M {
		c := infoNamed(tables[table]["columns"], key)
		admCheck(c != nil, "missing-column-"+key)
		return c
	}
	keys := apiStrings(obj(s.def["identity"])["localKey"])
	admCheck(uniqueIndex(tables[s.root], keys), "invalid-identity")
	for _, key := range keys {
		admCheck(!yes(column(s.root, key)["nullable"]), "nullable-identity")
	}
	if s.tenant != "" {
		admCheck(!yes(column(s.root, s.tenant)["nullable"]), "tenant")
	}
	for _, r := range s.links {
		admCheck(uniqueIndex(tables[r.table], r.right), "ambiguous-join")
		for i, left := range r.left {
			column(r.parent, left)
			column(r.table, r.right[i])
		}
	}
	previousFields := apiFields(previous)
	fields := apiFields(s.def)
	for _, field := range s.fields {
		key := str(field["key"])
		if key == "id" {
			continue
		}
		if obj(field["calc"]) != nil {
			s.expressions(field, func(t, k string) string { column(t, k); return k }, "mysql")
			continue
		}
		table, name := pathParts(s.binding(field, "read"))
		c := column(table, name)
		if field["mapping"] != nil {
			s.reference(field)
		} else {
			admCheck(typeCompatible(field, c, previousFields[key]), "incompatible-type-"+key)
		}
		if field["target"] != nil && field["target"] != "" {
			target, write := pathParts(s.binding(field, "write"))
			admCheck(!yes(column(target, write)["generated"]) && !yes(field["readOnly"]) && !yes(field["internal"]), "read-only")
		}
	}
	for op, item := range obj(s.def["operations"]) {
		rule := obj(item)
		writable := slices.Contains([]string{"create", "update", "delete"}, op)
		admCheck(writable || op == "read" || op == "export", "invalid-operation")
		if writable {
			admCheck(yes(s.def["writesConfirmed"]), "writes-confirmation")
			if source != nil {
				admCheck(yes(source["writes"]) && !yes(tables[s.root]["readOnly"]), "source-read-only")
			}
		}
		for _, key := range apiStrings(rule["fields"]) {
			f := fields[key]
			admCheck(f != nil && !yes(f["internal"]), "invalid-fields")
			if writable {
				admCheck(!yes(f["readOnly"]) && str(f["target"]) != "", "read-only")
			}
		}
	}
	return selected
}
func equalContract(a, b M) bool {
	x, y := maps.Clone(a), maps.Clone(b)
	delete(x, "execution")
	delete(y, "execution")
	return jsonText(x) == jsonText(y)
}
