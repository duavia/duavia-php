package main

import (
	"maps"
	"slices"
)

func apiScan(db DB, scope, conn, key string, def M, allowed []string, filters, sort, cursor any, limit int) (M, error) {
	if limit < 1 || limit > 200 {
		return nil, fault(422, "invalid-limit")
	}
	fields, read := apiFields(def), apiOps(def, "read")
	masks, err := apiMasks(db, scope, conn, key)
	if err != nil {
		return nil, err
	}
	usable := slices.DeleteFunc(slices.Clone(allowed), func(k string) bool { return masks[k] != nil })
	var query M
	if filters != nil {
		query, err = apiFilter(db, scope, conn, fields, apiIntersection(usable, apiStrings(read["filters"])), filters, 0)
		if err != nil {
			return nil, err
		}
	}
	sorts := arr(sort)
	if sort != nil && (len(sorts) == 0 || len(sorts) > 8) {
		return nil, fault(422, "invalid-sort")
	}
	order := []apiOrder{}
	sortable := apiIntersection(usable, apiStrings(read["sort"]))
	for _, v := range sorts {
		term := obj(v)
		k := str(term["field"])
		if !slices.Contains(sortable, k) || !apiSubset(slices.Collect(maps.Keys(term)), []string{"field", "desc"}) {
			return nil, fault(403, "sort-denied")
		}
		if d, ok := term["desc"]; ok {
			if _, b := d.(bool); !b {
				return nil, fault(422, "invalid-sort")
			}
		}
		typ := fields[k]["type"]
		order = append(order, apiOrder{k, yes(term["desc"]), typ == "integer" || typ == "decimal"})
	}
	order = append(order, apiOrder{"id", false, false})
	after := arr(cursor)
	if cursor != nil && len(after) != len(order) {
		return nil, fault(422, "invalid-cursor")
	}
	granted, rule, err := apiGrantRule(db, scope, conn, key, "inbound", "read")
	if err != nil {
		return nil, err
	}
	if granted == nil || !apiOwner(def, rule) {
		return nil, fault(403, "denied")
	}
	page, err := apiWindow(db, scope, key, order, query, rule, after, limit)
	if err != nil {
		return nil, err
	}
	var next any
	if len(page) > limit {
		next = page[limit-1].sort
		page = page[:limit]
	}
	items := []M{}
	for _, row := range page {
		projected, err := apiProject(db, scope, conn, def, row.local, row.data, allowed, false)
		if err != nil {
			return nil, err
		}
		items = append(items, projected)
	}
	return M{"items": items, "next": next}, nil
}
