package main

import (
	"maps"
	"slices"
)

func apiGrant(db DB, scope, conn, key, op string) (M, []string, error) {
	def, err := apiDefinition(db, key)
	if err != nil {
		return nil, nil, err
	}
	fields, rule, err := apiGrantRule(db, scope, conn, key, "inbound", op)
	if err != nil {
		return nil, nil, err
	}
	model := apiOps(def, op)
	if fields == nil || model == nil || op == "read" && !apiOwner(def, rule) {
		return nil, nil, fault(403, "denied")
	}
	allowed := apiIntersection(apiStrings(model["fields"]), fields)
	if op == "export" {
		_, read, err := apiGrant(db, scope, conn, key, "read")
		if err != nil {
			return nil, nil, err
		}
		out, _, err := apiGrantRule(db, scope, conn, key, "outbound", op)
		if err != nil {
			return nil, nil, err
		}
		allowed = apiIntersection(allowed, read, out)
		if !slices.Contains(allowed, "id") {
			return nil, nil, fault(403, "fields-denied")
		}
	}
	if op == "read" && len(allowed) == 0 {
		return nil, nil, fault(403, "fields-denied")
	}
	return def, allowed, nil
}

func apiMasks(db DB, scope, conn, key string) (M, error) {
	row, err := apiRule(db, scope, conn, key, "inbound", "read")
	if err != nil {
		return nil, err
	}
	if row == nil {
		return nil, fault(403, "denied")
	}
	return obj(decode(row["masks"])), nil
}

func apiApplyMasks(masks, data M) M {
	result := maps.Clone(data)
	for k, item := range masks {
		if data[k] == nil {
			continue
		}
		keep := num(obj(item)["keep"])
		text := []rune(str(data[k]))
		result[k] = "***"
		if keep > 0 && len(text) > keep {
			result[k] = "***" + string(text[len(text)-keep:])
		}
	}
	return result
}

func apiMask(db DB, scope, conn, key string, data M) (M, error) {
	masks, err := apiMasks(db, scope, conn, key)
	if err != nil {
		return nil, err
	}
	return apiApplyMasks(masks, data), nil
}
