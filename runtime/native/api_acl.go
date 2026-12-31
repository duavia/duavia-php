package main

import (
	"math/big"
	"regexp"
	"slices"
	"strings"
	"unicode"
	"unicode/utf8"
)

type apiDB = DB

var apiName = regexp.MustCompile(`^[A-Za-z][A-Za-z0-9_]{0,63}$`)
var apiKey = regexp.MustCompile(`^[a-z][a-z0-9_]{0,37}$`)

func apiID(v any, max int) bool {
	text, ok := v.(string)
	return ok && text != "" && utf8.RuneCountInString(text) <= max && strings.IndexFunc(text, func(r rune) bool { return !unicode.IsPrint(r) }) < 0
}

func apiStrings(v any) []string {
	if ss, ok := v.([]string); ok {
		return ss
	}
	out := []string{}
	for _, x := range arr(v) {
		out = append(out, str(x))
	}
	return out
}

func apiIntersection(sets ...[]string) []string {
	out := []string{}
	if len(sets) == 0 {
		return out
	}
	for _, k := range sets[0] {
		include := true
		for _, fields := range sets[1:] {
			if !slices.Contains(fields, k) {
				include = false
				break
			}
		}
		if include && !slices.Contains(out, k) {
			out = append(out, k)
		}
	}
	return out
}

func apiSubset(have, allowed []string) bool {
	for _, k := range have {
		if !slices.Contains(allowed, k) {
			return false
		}
	}
	return true
}

func apiFields(def M) map[string]M {
	fields := map[string]M{}
	for _, item := range arr(def["fields"]) {
		f := obj(item)
		fields[str(f["key"])] = f
	}
	return fields
}

func apiOps(def M, op string) M { return obj(obj(def["operations"])[op]) }

func apiDefinition(db DB, key string) (M, error) {
	if !apiKey.MatchString(key) {
		return nil, fault(404, "not-found")
	}
	row, err := one(db, "SELECT definition FROM ixl_objects WHERE object_key=? AND status='active'", key)
	if err != nil {
		return nil, err
	}
	def := obj(decode(row["definition"]))
	if def == nil || str(def["key"]) != key {
		return nil, fault(404, "not-found")
	}
	return def, nil
}

func apiRule(db DB, scope, conn, key, direction, op string) (M, error) {
	return one(db, `SELECT p.fields,p.record_filter,p.masks FROM ixl_permissions p
        JOIN ixl_connections c USING(scope_id,connection_id) JOIN ixl_scopes s ON s.scope_id=p.scope_id
        WHERE p.scope_id=? AND p.connection_id=? AND p.object_key=? AND p.direction=?
        AND p.operation=? AND c.status='active' AND s.status='active'`, scope, conn, key, direction, op)
}

func apiGrantRule(db DB, scope, conn, key, direction, op string) ([]string, M, error) {
	row, err := apiRule(db, scope, conn, key, direction, op)
	if err != nil || row == nil {
		return nil, nil, err
	}
	return apiStrings(decode(row["fields"])), obj(decode(row["record_filter"])), nil
}

func apiMatches(db DB, scope, conn, key, direction, op string, data M) (bool, error) {
	fields, rule, err := apiGrantRule(db, scope, conn, key, direction, op)
	if err != nil || fields == nil {
		return false, err
	}
	return rule == nil || apiEvaluate(rule, data), nil
}

func apiEvaluate(rule, data M) bool {
	for _, group := range []string{"and", "or"} {
		if list, exists := rule[group]; exists {
			if len(arr(list)) == 0 {
				return false
			}
			for _, child := range arr(list) {
				if apiEvaluate(obj(child), data) == (group == "or") {
					return group == "or"
				}
			}
			return group == "and"
		}
	}
	value, ok := data[str(rule["field"])]
	if !ok {
		return false
	}
	target := rule["value"]
	switch str(rule["op"]) {
	case "isNull":
		return (value == nil) == (target == nil || yes(target))
	case "eq":
		return jsonText(value) == jsonText(target)
	case "in":
		for _, item := range arr(target) {
			if jsonText(value) == jsonText(item) {
				return true
			}
		}
		return false
	}
	if value == nil || target == nil {
		return false
	}
	a, b := str(value), str(target)
	cmp := strings.Compare(a, b)
	if apiDecimal.MatchString(a) && apiDecimal.MatchString(b) {
		x, _ := new(big.Rat).SetString(a)
		y, _ := new(big.Rat).SetString(b)
		cmp = x.Cmp(y)
	}
	switch str(rule["op"]) {
	case "gt":
		return cmp > 0
	case "lt":
		return cmp < 0
	case "gte":
		return cmp >= 0
	case "lte":
		return cmp <= 0
	}
	return false
}

func apiOwner(def, rule M) bool {
	for _, f := range apiFields(def) {
		if yes(f["internal"]) {
			for len(rule) == 1 && len(arr(rule["and"])) == 1 {
				rule = obj(arr(rule["and"])[0])
			}
			return len(rule) == 3 && rule["field"] == "duaviaOwner" && rule["op"] == "eq" && str(rule["value"]) != "" && apiValidate(f, rule["value"]) == nil
		}
	}
	return true
}
