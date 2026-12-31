package main

import (
	"fmt"
	"maps"
	"slices"
)

func apiRef(name string) M   { return M{"$ref": "#/components/schemas/" + name} }
func apiParam(name string) M { return M{"$ref": "#/components/parameters/" + name} }

func apiObject(fields M, required ...string) M {
	schema := M{"type": "object", "properties": fields, "additionalProperties": false}
	if len(required) > 0 {
		schema["required"] = slices.Compact(slices.Sorted(slices.Values(required)))
	}
	return schema
}

func apiArray(item M, limit int) M {
	schema := M{"type": "array", "items": item}
	if limit > 0 {
		schema["minItems"], schema["maxItems"] = 1, limit
	}
	return schema
}

func apiPage(item M) M {
	return apiObject(M{"items": apiArray(item, 0), "next_cursor": M{"type": []string{"string", "null"}}}, "items", "next_cursor")
}

func apiField(f M, nullable bool) M {
	typ := str(f["type"])
	base := "string"
	if typ == "boolean" || typ == "integer" {
		base = typ
	}
	result := M{"type": base}
	if nullable && yes(f["nullable"]) {
		result["type"] = []string{base, "null"}
	}
	if f["mapping"] != nil {
		result["minLength"], result["maxLength"] = 1, 160
		return result
	}
	switch typ {
	case "string":
		if num(f["length"]) > 0 {
			result["maxLength"] = f["length"]
		}
	case "date":
		result["format"] = "date"
	case "datetime":
		result["format"] = "date-time"
	case "decimal":
		precision, scale := num(f["precision"]), num(f["scale"])
		if precision == 0 {
			precision = 65
		}
		suffix := `(\.[0-9]+)?`
		if f["scale"] != nil {
			result["x-scale"] = scale
			suffix = ""
			if scale > 0 {
				suffix = fmt.Sprintf(`\.[0-9]{%d}`, scale)
			}
		}
		result["x-precision"] = precision
		result["pattern"] = fmt.Sprintf("^-?[0-9]{1,%d}%s$", max(1, precision-scale), suffix)
	}
	return result
}

func apiProjection(fields map[string]M, names, required []string) M {
	props := M{}
	for _, name := range names {
		props[name] = apiField(fields[name], true)
	}
	return apiObject(props, required...)
}

func apiEventShape(key, op string, data, expected M) M {
	props := M{"object_key": M{"const": key}, "operation": M{"const": op}, "data": data}
	for _, name := range []string{"event_id", "root_event_id", "correlation_id", "delivery_id"} {
		props[name] = apiRef("Identifier")
	}
	if op == "export" {
		props["batch_id"] = apiRef("Identifier")
	}
	required := slices.Collect(maps.Keys(props))
	if expected != nil {
		props["expected"] = expected
		if expected["required"] != nil {
			required = append(required, "expected")
		}
	}
	return apiObject(props, required...)
}

func apiFilters(fields map[string]M, names []string, schema string) M {
	branches := []M{}
	for _, op := range []string{"and", "or"} {
		branches = append(branches, apiObject(M{op: apiArray(apiRef(schema), 32)}, op))
	}
	for _, name := range names {
		f := fields[name]
		ops := []string{"eq"}
		switch f["type"] {
		case "integer", "decimal", "date", "datetime":
			ops = append(ops, "lt", "lte", "gt", "gte")
		}
		v := apiField(f, false)
		specs := [][2]M{{{"enum": ops}, v}, {{"const": "in"}, apiArray(v, 200)}, {{"const": "isNull"}, {"type": "boolean"}}}
		for _, pair := range specs {
			keys := []string{"field", "op"}
			if pair[0]["const"] != "isNull" {
				keys = append(keys, "value")
			}
			branches = append(branches, apiObject(M{"field": M{"const": name}, "op": pair[0], "value": pair[1]}, keys...))
		}
	}
	return M{"oneOf": branches}
}

func apiExpected(name string, required bool) M {
	return M{"name": "IXL-Expected", "in": "header", "required": required, "schema": M{
		"type": "string", "contentEncoding": "base64url", "contentMediaType": "application/json", "contentSchema": apiRef(name + ".Expected"),
	}}
}

func apiContent(schema M) M { return M{"application/json": M{"schema": schema}} }
func apiPayload(schema M) M { return M{"required": true, "content": apiContent(schema)} }
func apiQuery(name string, schema M) M {
	return M{"name": name, "in": "query", "content": apiContent(schema)}
}
