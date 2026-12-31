package main

import (
	"encoding/json"
	"strings"
)

func (s *Server) ownership(db DB, catalog M, p *objectPlan, spec M, partner string) (M, error) {
	internal := []M{}
	for _, f := range p.fields {
		if yes(f["internal"]) {
			internal = append(internal, f)
		}
	}
	admCheck(len(spec) == 3, "partner-owner")
	if spec["mode"] == "all" {
		admCheck(len(internal) == 0 && spec["source"] == "" && spec["lookup"] == "", "partner-owner")
		return nil, nil
	}
	admCheck(spec["mode"] == "own" && len(internal) == 1 && internal[0]["key"] == "duaviaOwner" && internal[0]["source"] == spec["source"], "partner-owner")
	value := partner
	if lookup := str(spec["lookup"]); lookup != "" {
		from, local := pathParts(spec["source"])
		table, label := pathParts(lookup)
		for _, f := range p.fields {
			admCheck(f["source"] != lookup, "partner-owner")
		}
		ref := ""
		for _, v := range arr(infoNamed(catalog["tables"], from)["foreignKeys"]) {
			fk := obj(v)
			if yes(fk["localSchema"]) && fk["target"] == table && jsonText(fk["columns"]) == jsonText([]string{local}) && len(arr(fk["references"])) == 1 {
				admCheck(ref == "", "partner-owner")
				ref = identifier(arr(fk["references"])[0])
			}
		}
		target := infoNamed(catalog["tables"], table)
		admCheck(ref != "" && uniqueIndex(target, []string{ref}) && infoNamed(target["columns"], label) != nil, "partner-owner")
		driver := "mysql"
		if source := obj(s.Config["source"]); source != nil {
			other, e := s.source(source)
			if e != nil {
				return nil, e
			}
			defer other.Close()
			db = other
			driver = str(source["driver"])
		}
		q := func(n string) string { return sourceQuote(driver, n) }
		prefix, suffix := "", " LIMIT 2"
		if driver == "sqlserver" {
			prefix, suffix = "TOP (2) ", ""
		}
		if driver == "oracle" {
			suffix = " FETCH FIRST 2 ROWS ONLY"
		}
		query := "SELECT " + prefix + q(ref) + " AS owner_key," + q(label) + " AS owner_label FROM " + q(table) + " WHERE " + q(label) + "=?" + suffix
		found, e := rows(db, sourceBind(driver, query), partner)
		if e != nil {
			return nil, e
		}
		admCheck(len(found) == 1, "partner-owner")
		r := lowerKeys(found[0])
		admCheck(str(r["owner_label"]) == partner, "partner-owner")
		value = str(r["owner_key"])
	}
	admCheck(strings.TrimSpace(value) == value && value != "", "partner-owner")
	var owner any = value
	if internal[0]["type"] == "integer" {
		admCheck(apiInteger.MatchString(value), "partner-owner")
		owner = json.Number(value)
	}
	admCheck(apiValidate(internal[0], owner) == nil, "partner-owner")
	return M{"field": "duaviaOwner", "op": "eq", "value": owner}, nil
}
