package main

import (
	"maps"
	"slices"
	"strings"
)

func apiAddParam(operation, param M) {
	operation["parameters"] = append(operation["parameters"].([]M), param)
}

func (a *apiSpec) object(def M, grants, mapped map[string]M) {
	key := str(def["key"])
	fields := apiFields(def)
	visible := maps.Clone(fields)
	grant := func(op string) []string { return apiStrings(decode(grants[op]["fields"])) }
	allowed := func(op string) []string {
		return apiIntersection(apiStrings(apiOps(def, op)["fields"]), grant("inbound."+op))
	}
	read := allowed("read")
	if !apiOwner(def, obj(decode(grants["inbound.read"]["record_filter"]))) {
		read = nil
	}
	masks := obj(decode(grants["inbound.read"]["masks"]))
	for k := range masks {
		visible[k] = M{"type": "string", "nullable": fields[k]["nullable"]}
	}
	path := "/objects/" + key
	item := path + "/{external_id}"
	if len(read) > 0 {
		model := a.define(key+".Read", apiProjection(visible, read, read))
		a.route("get", item, key+".one", model, "external_id")
		listing := a.route("get", path, key+".list", apiPage(model), "limit", "cursor")
		usable := slices.DeleteFunc(slices.Clone(read), func(k string) bool { return masks[k] != nil })
		slices.Sort(usable)
		if names := apiIntersection(usable, apiStrings(apiOps(def, "read")["filters"])); len(names) > 0 {
			name := key + ".ReadFilter"
			apiAddParam(listing, apiQuery("filters", a.define(name, apiFilters(fields, names, name))))
		}
		if order := apiIntersection(usable, apiStrings(apiOps(def, "read")["sort"])); len(order) > 0 {
			sort := apiObject(M{"field": M{"enum": order}, "desc": M{"type": "boolean"}}, "field")
			apiAddParam(listing, apiQuery("sort", apiArray(sort, 8)))
		}
	}
	export := apiIntersection(allowed("export"), read, grant("outbound.export"))
	if slices.Contains(export, "id") {
		a.items = append(a.items, a.define(key+".ExportItem", apiProjection(visible, export, export)))
	}
	mappedOut := false
	for route := range mapped {
		if strings.HasPrefix(route, "outbound.") {
			mappedOut = true
		}
	}
	for _, op := range []string{"create", "update", "delete", "export"} {
		name := key + "." + op
		rule := apiOps(def, op)
		mandatory, conditional := apiStrings(rule["expected"]), apiStrings(rule["expectedOnChange"])
		checks := append(slices.Clone(mandatory), conditional...)
		published := apiIntersection(read, grant("outbound."+op))
		if op == "export" {
			published = export
		}
		if slices.Contains(published, "id") && (str(a.destination["destination"]) != "" || str(a.destination["topic_arn"]) != "" || str(a.destination["queue_url"]) != "") {
			if mapping := mapped["outbound."+op]; mappedOut {
				if mapping != nil && apiSubset(slices.Collect(maps.Keys(obj(mapping["fields"]))), published) {
					a.mappedHook(name, visible, mapping, rule)
				}
			} else {
				var expected M
				if before := apiIntersection(published, checks); len(before) > 0 {
					expected = apiProjection(visible, before, nil)
				}
				a.published = append(a.published, a.define(name+".Outbound", apiEventShape(key, op, apiProjection(visible, published, published), expected)))
			}
		}
		if op == "export" || rule == nil || !yes(def["writesConfirmed"]) || grants["inbound."+op] == nil {
			continue
		}
		required := apiStrings(rule["required"])
		writable := slices.DeleteFunc(allowed(op), func(k string) bool { return slices.Contains(conditional, k) && !slices.Contains(read, k) })
		if !apiSubset(required, writable) || !apiSubset(mandatory, read) || op == "update" && len(writable) == 0 {
			continue
		}
		var expected M
		if names := apiIntersection(checks, read); len(names) > 0 {
			expected = apiProjection(fields, names, mandatory)
			expected["x-required-on-change"] = apiIntersection(conditional, writable)
			a.define(name+".Expected", expected)
		}
		if op == "delete" {
			route := a.route("delete", item, name, nil, "external_id")
			if expected != nil {
				apiAddParam(route, apiExpected(name, len(mandatory) > 0))
			}
		} else {
			data := apiProjection(fields, writable, required)
			if op == "update" {
				data["minProperties"] = 1
			}
			args := M{"data": a.define(name+".Data", data)}
			if op == "create" {
				args["external_id"] = apiRef("ExternalId")
			}
			if expected != nil {
				args["expected"] = apiRef(name + ".Expected")
			}
			need := []string{"data"}
			if len(mandatory) > 0 {
				need = append(need, "expected")
			}
			command := a.define(name+".Command", apiObject(args, need...))
			if op == "create" {
				a.route("post", path, name, command)
			} else {
				a.route("patch", item, name, command, "external_id")
			}
		}
		payload := apiProjection(fields, append(append(slices.Clone(read), writable...), "id"), append(slices.Clone(required), "id"))
		a.received = append(a.received, a.define(name+".Inbound", apiEventShape(key, op, payload, expected)))
		if mapping := mapped["inbound."+op]; mapping != nil {
			need := slices.Clone(required)
			if op != "create" || mapping["format"] == "ixl" {
				need = append(need, "id")
			}
			if mapping["format"] == "ixl" {
				writable = append(writable, mandatory...)
				need = append(need, mandatory...)
			}
			selected := M{}
			for k, v := range obj(mapping["fields"]) {
				if k == "id" || slices.Contains(writable, k) {
					selected[k] = v
				}
			}
			if !apiSubset(need, slices.Collect(maps.Keys(selected))) || op == "update" && len(selected) < 2 {
				continue
			}
			route := a.route("post", "/mapped/"+key+"/"+op, name+".mapped", nil)
			if expected != nil && mapping["format"] != "ixl" {
				apiAddParam(route, apiExpected(name, len(mandatory) > 0))
			}
			route["requestBody"] = apiMappedPayload(fields, mapping, selected, need, rule)
		}
	}
}
