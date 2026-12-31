package main

import (
	"maps"
	"slices"
	"strings"
)

type admImpactKey struct{ object, scope, connection, direction, operation string }
type admImpactGrant struct {
	partner                  string
	granted, filters, mapped []string
	format                   any
}

func admPredicateKeys(rule M) []string {
	if name := str(rule["field"]); name != "" {
		return []string{name}
	}
	names := []string{}
	for _, op := range []string{"and", "or"} {
		for _, raw := range arr(rule[op]) {
			names = append(names, admPredicateKeys(obj(raw))...)
		}
	}
	return names
}

func admImpactRoutes(db DB, keys []string, objects map[string]*admImpact) error {
	args := make([]any, len(keys))
	for i, name := range keys {
		args[i] = name
	}
	marks := "(" + strings.Repeat("?,", len(keys)-1) + "?)"
	routes := map[admImpactKey]*admImpactGrant{}
	order := []admImpactKey{}
	for _, source := range []string{"ixl_permissions", "ixl_rest_mappings"} {
		extra := "p.record_filter"
		if source == "ixl_rest_mappings" {
			extra = "p.format"
		}
		items, err := rows(db, `SELECT p.scope_id,p.connection_id,c.connection_key,p.direction,p.operation,p.object_key,
            p.fields,`+extra+" FROM "+source+` p JOIN ixl_connections c USING(scope_id,connection_id)
            WHERE p.object_key IN `+marks+" ORDER BY p.scope_id,c.connection_key,p.direction,p.operation", args...)
		if err != nil {
			return err
		}
		for _, item := range items {
			key := admImpactKey{str(item["object_key"]), str(item["scope_id"]), str(item["connection_id"]),
				str(item["direction"]), str(item["operation"])}
			grant := routes[key]
			if grant == nil {
				grant = &admImpactGrant{partner: str(item["connection_key"])}
				routes[key] = grant
				order = append(order, key)
			}
			if source == "ixl_permissions" {
				grant.granted = apiStrings(decode(item["fields"]))
				grant.filters = admPredicateKeys(obj(decode(item["record_filter"])))
			} else {
				grant.format = item["format"]
				grant.mapped = slices.Collect(maps.Keys(obj(apiUnpack(item)["fields"])))
			}
		}
	}
	for _, key := range order {
		grant := routes[key]
		object := objects[key.object]
		filters, granted := slices.Clone(grant.filters), grant.granted
		if key.direction == "outbound" || key.operation == "export" {
			read := routes[admImpactKey{key.object, key.scope, key.connection, "inbound", "read"}]
			if read == nil {
				granted = nil
			} else {
				filters = append(filters, read.filters...)
				granted = apiIntersection(granted, read.granted)
			}
		}
		relevant := slices.Concat(filters, granted, grant.mapped)
		if slices.Contains(admWrites, key.operation) {
			op := apiOps(object.shape.def, key.operation)
			relevant = append(relevant, apiStrings(op["expected"])...)
			relevant = append(relevant, apiStrings(op["expectedOnChange"])...)
		}
		matched := apiIntersection(slices.Sorted(maps.Keys(object.fields)), relevant)
		direct := object.structural || object.required && key.operation == "create" && key.direction == "inbound"
		if !direct && len(matched) == 0 {
			continue
		}
		severity := "compatible"
		for _, name := range matched {
			severity = admSeverity(severity, str(object.fields[name]))
		}
		if direct {
			severity = str(object.result["status"])
		}
		object.connections = append(object.connections, M{
			"scope_id": key.scope, "connection": grant.partner, "direction": key.direction, "operation": key.operation,
			"fields": matched, "status": severity, "filter": len(apiIntersection(matched, filters)) > 0, "format": grant.format,
		})
	}
	return nil
}
