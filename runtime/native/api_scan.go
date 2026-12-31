package main

import (
	"maps"
	"math/big"
	"slices"
	"strings"
)

func apiQuote(key string) string {
	return "\x60" + strings.ReplaceAll(key, "\x60", "\x60\x60") + "\x60"
}

func apiFilter(db DB, scope, conn string, fields map[string]M, allowed []string, input any, depth int) (M, error) {
	rule := obj(input)
	if depth > 8 || rule == nil {
		return nil, fault(422, "filter-invalid")
	}
	for _, group := range []string{"and", "or"} {
		if list, exists := rule[group]; exists {
			terms := arr(list)
			if len(rule) != 1 || len(terms) < 1 || len(terms) > 32 {
				return nil, fault(422, "filter-invalid")
			}
			out := []any{}
			for _, term := range terms {
				child, err := apiFilter(db, scope, conn, fields, allowed, term, depth+1)
				if err != nil {
					return nil, err
				}
				out = append(out, child)
			}
			return M{group: out}, nil
		}
	}
	key, op := str(rule["field"]), str(rule["op"])
	field := fields[key]
	if field == nil || !slices.Contains(allowed, key) || !apiSubset(slices.Collect(maps.Keys(rule)), []string{"field", "op", "value"}) {
		return nil, fault(403, "filter-denied")
	}
	if op == "isNull" {
		if v, ok := rule["value"]; ok {
			if _, b := v.(bool); !b {
				return nil, fault(422, "null-filter")
			}
		}
		return rule, nil
	}
	list := []any{rule["value"]}
	switch op {
	case "in":
		list = slices.Clone(arr(rule["value"]))
		if len(list) < 1 || len(list) > 200 {
			return nil, fault(422, "invalid-membership")
		}
	case "lt", "lte", "gt", "gte":
		if !slices.Contains([]string{"integer", "decimal", "date", "datetime"}, str(field["type"])) {
			return nil, fault(422, "invalid-comparison")
		}
	case "eq":
	default:
		return nil, fault(422, "invalid-comparison")
	}
	for i, value := range list {
		if value == nil {
			return nil, fault(422, "missing-filter-value")
		}
		if err := apiValidate(field, value); err != nil {
			return nil, err
		}
		list[i] = apiNormalized(field, value)
		if mapped := str(field["mapping"]); mapped != "" {
			local, err := apiLocal(db, scope, conn, mapped, str(value), false)
			if err != nil {
				return nil, err
			}
			list[i] = local
		}
	}
	normalized := maps.Clone(rule)
	if op == "in" {
		normalized["value"] = list
	} else {
		normalized["value"] = list[0]
	}
	return normalized, nil
}

type apiOrder struct {
	key           string
	desc, numeric bool
}
type apiItem struct {
	data  M
	local string
	sort  []any
}

func apiCompare(order []apiOrder, left, right []any) int {
	for i, term := range order {
		a, b := left[i], right[i]
		diff := 0
		if a == nil || b == nil {
			if a != nil {
				diff = 1
			} else if b != nil {
				diff = -1
			}
		} else if term.numeric {
			x, xok := new(big.Rat).SetString(str(a))
			y, yok := new(big.Rat).SetString(str(b))
			if xok && yok {
				diff = x.Cmp(y)
			} else {
				diff = strings.Compare(str(a), str(b))
			}
		} else {
			diff = strings.Compare(str(a), str(b))
		}
		if term.desc {
			diff = -diff
		}
		if diff != 0 {
			return diff
		}
	}
	return 0
}

func apiWindow(db DB, scope, key string, order []apiOrder, query, rule M, after []any, limit int) ([]apiItem, error) {
	sql := "SELECT _key,_data FROM " + apiQuote("ixl_src_"+key) + " WHERE _scope=?"
	args := []any{scope}
	keyColumn := "_key"
	if apiExternalSource() {
		sql = "SELECT local_key,data FROM ixl_source_rows WHERE scope_id=? AND object_key=?"
		args = append(args, key)
		keyColumn = "local_key"
	}
	if len(order) == 1 {
		if len(after) > 0 {
			sql += " AND " + keyColumn + ">?"
			args = append(args, after[0])
		}
		sql += " ORDER BY " + keyColumn
		if rule == nil && query == nil {
			sql += " LIMIT ?"
			args = append(args, limit+1)
		}
	}
	records, err := db.Query(sql, args...)
	if err != nil {
		return nil, err
	}
	defer records.Close()
	page := make([]apiItem, 0, limit+2)
	for records.Next() {
		var local, raw string
		if err = records.Scan(&local, &raw); err != nil {
			return nil, err
		}
		data := obj(decode(raw))
		if data == nil || str(data["id"]) != local {
			return nil, fault(503, "invalid-record")
		}
		if rule != nil && !apiEvaluate(rule, data) || query != nil && !apiEvaluate(query, data) {
			continue
		}
		values := make([]any, len(order))
		for i, term := range order {
			values[i] = data[term.key]
		}
		values[len(order)-1] = local
		if len(after) > 0 && apiCompare(order, values, after) <= 0 {
			continue
		}
		item := apiItem{data, local, values}
		if len(order) == 1 {
			page = append(page, item)
			if len(page) > limit {
				break
			}
		} else {
			index, _ := slices.BinarySearchFunc(page, item, func(a, b apiItem) int { return apiCompare(order, a.sort, b.sort) })
			if index <= limit {
				page = slices.Insert(page, index, item)
				if len(page) > limit+1 {
					page = page[:limit+1]
				}
			}
		}
	}
	return page, records.Err()
}
