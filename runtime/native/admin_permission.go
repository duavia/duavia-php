package main

import (
	"slices"
	"strings"
)

func admValidRule(rule M, fields map[string]M, depth int) error {
	if depth >= 10 || rule == nil {
		return fault(422, "invalid-filter")
	}
	for _, key := range []string{"and", "or"} {
		if raw, exists := rule[key]; exists {
			group := arr(raw)
			if len(group) < 1 || len(group) > 100 || len(rule) != 1 {
				return fault(422, "invalid-filter")
			}
			for _, child := range group {
				if err := admValidRule(obj(child), fields, depth+1); err != nil {
					return err
				}
			}
			return nil
		}
	}
	field, op := fields[str(rule["field"])], str(rule["op"])
	if field == nil || field["mapping"] != nil || !slices.Contains([]string{"eq", "in", "isNull", "gt", "lt", "gte", "lte"}, op) {
		return fault(422, "invalid-filter")
	}
	if op == "isNull" {
		value, exists := rule["value"]
		_, ok := value.(bool)
		return require(!exists || ok, "invalid-filter")
	}
	if op != "eq" && op != "in" && !slices.Contains([]string{"date", "datetime", "integer", "decimal"}, str(field["type"])) {
		return fault(422, "invalid-filter")
	}
	values := []any{rule["value"]}
	if op == "in" {
		values = arr(rule["value"])
	}
	if len(values) == 0 || len(values) > 200 {
		return fault(422, "invalid-filter")
	}
	for i, value := range values {
		if value == nil || apiValidate(field, value) != nil {
			return fault(422, "invalid-filter")
		}
		values[i] = apiNormalized(field, value)
	}
	if op == "in" {
		rule["value"] = values
	} else {
		rule["value"] = values[0]
	}
	return nil
}

func (a admRequest) resolve() (string, error) {
	id := admText(a.body["connection_id"])
	row, err := one(a.db, "SELECT connection_id FROM ixl_connections WHERE scope_id=? AND connection_id=?", a.scope, id)
	if err != nil {
		return "", err
	}
	if row == nil {
		return "", fault(404, "connection")
	}
	return id, nil
}

func (a admRequest) permission() error {
	id, err := a.resolve()
	if err != nil {
		return err
	}
	key, dir, op := admText(a.body["object_key"]), admText(a.body["direction"]), admText(a.body["operation"])
	ids := []any{a.scope, id, key, dir, op}
	if a.body["remove"] == true {
		return admAffected(a.db, `DELETE FROM ixl_permissions WHERE scope_id=? AND connection_id=? AND object_key=?
            AND direction=? AND operation=?`, ids...)
	}
	definition, err := apiDefinition(a.db, key)
	if err != nil {
		return err
	}
	source := op
	if dir == "outbound" {
		admCheck(slices.Contains([]string{"create", "update", "delete", "export"}, op), "operation")
		source = "read"
	} else {
		admCheck(dir == "inbound" && apiOps(definition, op) != nil, "operation")
	}
	fields := apiStrings(a.body["fields"])
	_, typed := a.body["fields"].([]string)
	_, list := a.body["fields"].([]any)
	admCheck((typed || list) && apiSubset(fields, apiStrings(apiOps(definition, source)["fields"])), "fields")
	rule := obj(a.body["record_filter"])
	admCheck(a.body["record_filter"] == nil || rule != nil, "invalid-filter")
	if dir == "inbound" && op == "read" {
		admCheck(apiOwner(definition, rule), "partner-owner")
	}
	var filter, masks any
	if len(rule) > 0 {
		if err := admValidRule(rule, apiFields(definition), 0); err != nil {
			return err
		}
		filter = jsonText(rule)
	}
	rules := obj(a.body["masks"])
	admCheck(a.body["masks"] == nil || rules != nil, "invalid-mask")
	for name, value := range rules {
		spec := obj(value)
		admCheck(op == "read" && name != "id" && slices.Contains(fields, name) &&
			(len(spec) == 1 && spec["op"] == "redact" || len(spec) == 2 && spec["op"] == "mask" && admNumber(spec["keep"], 1, 16)), "invalid-mask")
	}
	if len(rules) > 0 {
		masks = jsonText(rules)
	}
	return exec(a.db, `INSERT INTO ixl_permissions(scope_id,connection_id,object_key,direction,operation,fields,record_filter,masks)
        VALUES(?,?,?,?,?,?,?,?) AS fresh ON DUPLICATE KEY UPDATE fields=fresh.fields,
        record_filter=fresh.record_filter,masks=fresh.masks`, append(ids, jsonText(fields), filter, masks)...)
}

func (a admRequest) identity() (M, error) {
	id, err := a.resolve()
	if err != nil {
		return nil, err
	}
	key := str(a.body["object_key"])
	def, err := apiDefinition(a.db, key)
	if err != nil {
		return nil, err
	}
	identity := obj(def["identity"])
	count := len(arr(identity["localKey"]))
	if obj(identity["tenant"])["column"] != nil {
		count--
	}
	parts := arr(a.body["identity_key"])
	admCheck(count > 0 && len(parts) == count && apiID(a.body["external_id"], 160), "identity")
	items := []string{}
	for _, part := range parts {
		_, ok := part.(string)
		admCheck(ok, "identity")
		items = append(items, jsonText(part))
	}
	local := "[" + strings.Join(items, ", ") + "]"
	if _, err := apiRecord(a.db, a.scope, key, local, false); err != nil {
		return nil, err
	}
	external, err := apiExternal(a.db, a.scope, id, key, local, str(a.body["external_id"]), false)
	return M{"external_id": external}, err
}
