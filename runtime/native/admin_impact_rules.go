package main

import (
	"maps"
	"slices"
)

func admSeverity(a, b string) string {
	if a == "affected" || b == "affected" {
		return "affected"
	}
	if a == "review" || b == "review" {
		return "review"
	}
	return "compatible"
}

func admClassify(field M, dependency, change string, candidate M) string {
	switch change {
	case "dropColumn", "dropTable", "renameTable", "renameColumn":
		return "affected"
	}
	if dependency == "identity" && change == "allowNull" {
		return "affected"
	}
	if dependency == "identity" || dependency == "relations" {
		return "review"
	}
	if change == "allowNull" {
		if yes(field["nullable"]) {
			return "compatible"
		}
		return "affected"
	}
	if change == "requireValue" {
		if yes(field["nullable"]) && str(field["target"]) != "" {
			return "affected"
		}
		return "compatible"
	}
	if dependency == "calculation" {
		kind := str(candidate["type"])
		valid := kind == "decimal" || sizes[kind] != 0
		if obj(field["calc"])["op"] == "concat" {
			valid = kind == "char" || kind == "varchar" || admTextLengths[kind] > 0
		}
		if valid {
			return "review"
		}
		return "affected"
	}
	if field["mapping"] != nil {
		return "review"
	}
	if typeCompatible(maps.Clone(field), candidate, field) {
		return "compatible"
	}
	return "affected"
}

func admDependency(s *shape, table, column string) string {
	if column == "" {
		return "table"
	}
	if s.root == table && slices.Contains(s.identity, column) || s.tenants[table] == column {
		return "identity"
	}
	for _, r := range s.links {
		if r.table == table && slices.Contains(r.right, column) || r.parent == table && slices.Contains(r.left, column) {
			return "relations"
		}
	}
	return ""
}

func admDescribe(s *shape, table, column, change string, candidate M) *admImpact {
	if !slices.Contains(s.tables, table) {
		return nil
	}
	dependency := admDependency(s, table, column)
	structural := dependency != ""
	create := apiOps(s.def, "create")
	writes := s.root == table
	for _, link := range s.links {
		if link.table == table && link.owned {
			writes = true
		}
	}
	required := change == "requireValue" && create != nil && writes && candidate["defaultValue"] == nil &&
		!yes(candidate["generated"]) && !yes(candidate["autoIncrement"]) && !structural
	fields := M{}
	level := "compatible"
	if structural {
		level = admClassify(nil, dependency, change, candidate)
	} else {
		matches := func(source any) bool {
			if source == nil || source == "" {
				return false
			}
			t, c := pathParts(source)
			return t == table && c == column
		}
		dependency = "fields"
		for _, field := range s.fields {
			name := str(field["key"])
			target := matches(s.binding(field, "write"))
			if target && slices.Contains(apiStrings(create["required"]), name) {
				required = false
			}
			kind := "fields"
			if field["calc"] != nil {
				if !slices.ContainsFunc(arr(s.binding(field, "args")), matches) {
					continue
				}
				dependency, kind = "calculation", "calculation"
			} else if !target && !matches(s.binding(field, "read")) {
				continue
			}
			rating := admClassify(field, kind, change, candidate)
			fields[name] = rating
			level = admSeverity(level, rating)
		}
	}
	if !structural && !required && len(fields) == 0 {
		return nil
	}
	if required {
		level = "affected"
	}
	ops := []string{}
	for name, value := range obj(s.def["operations"]) {
		affected := structural || name == "create" && required
		for _, attr := range []string{"fields", "required", "filters", "sort", "expected", "expectedOnChange"} {
			for _, key := range apiStrings(obj(value)[attr]) {
				if fields[key] != nil {
					affected = true
				}
			}
		}
		if affected {
			ops = append(ops, name)
		}
	}
	slices.Sort(ops)
	result := M{"object_key": s.key, "dependency": dependency, "status": level, "fields": fields, "required": required, "operations": ops}
	return &admImpact{s, result, fields, structural, required, []M{}}
}
