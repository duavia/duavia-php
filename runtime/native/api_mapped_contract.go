package main

import (
	"maps"
	"slices"
	"strings"
)

func apiMappedField(f, rule M, inbound bool) M {
	if rule == nil {
		return apiField(f, true)
	}
	types := []string{"string"}
	schema := M{}
	switch rule["op"] {
	case "split", "join":
		types = []string{"array"}
		items := M{"type": "string"}
		if rule["op"] == "join" {
			items["type"] = []string{"string", "number", "boolean"}
		}
		schema = M{"maxItems": 4096, "items": items}
	case "formula", "currency":
		if inbound {
			types = append(types, "number")
		}
	case "if", "concat":
		if inbound {
			types = append(types, "number", "boolean")
		}
	}
	if yes(f["nullable"]) {
		types = append(types, "null")
	}
	schema["type"] = types
	return schema
}

func apiMappedPayload(fields map[string]M, mapping, paths M, required []string, rule M) M {
	format := str(mapping["format"])
	inbound := mapping["direction"] == "inbound"
	var schema M
	if slices.Contains([]string{"json", "xml", "msgpack", "ixl"}, format) {
		var model func(tree M) M
		model = func(tree M) M {
			props := M{}
			keys := []string{}
			for part, v := range tree {
				if obj(v) != nil {
					child := model(obj(v))
					props[part] = child
					if child["required"] != nil {
						keys = append(keys, part)
					}
				} else {
					key := str(v)
					props[part] = apiMappedField(fields[key], obj(obj(mapping["transforms"])[key]), inbound)
					if slices.Contains(required, key) {
						keys = append(keys, part)
					}
				}
			}
			return apiObject(props, keys...)
		}
		tree, _ := apiTree(paths)
		schema = model(tree)
		if format == "xml" {
			schema["xml"] = M{"name": mapping["root"]}
		}
		if format == "ixl" {
			old := M{}
			var expected M
			need := []string{}
			for _, k := range append(apiStrings(rule["expected"]), apiStrings(rule["expectedOnChange"])...) {
				if path, ok := paths[k]; ok {
					old[str(path)] = apiField(fields[k], true)
					if slices.Contains(apiStrings(rule["expected"]), k) {
						need = append(need, str(path))
					}
				}
			}
			if len(old) > 0 {
				expected = apiObject(old, need...)
			}
			schema = apiEventShape(str(mapping["object_key"]), str(mapping["operation"]), schema, expected)
		}
	} else {
		schema = apiProfileSchema(mapping, paths, required)
	}
	content := M{apiMedia(format): M{"schema": schema}}
	if inbound {
		for _, mime := range apiAccept[format] {
			content[mime] = M{"schema": schema}
		}
	}
	return M{"required": true, "content": content}
}

func (a *apiSpec) mappedHook(name string, fields map[string]M, mapping, rule M) {
	method := strings.ToLower(str(mapping["method"]))
	op := M{"parameters": []M{apiParam("Idempotency-Key")}, "security": []M{{"bearer": []string{}}},
		"responses": M{"2XX": M{"description": "Accepted by recipient"}}}
	if method != "delete" {
		paths := obj(mapping["fields"])
		body := apiMappedPayload(fields, mapping, paths, slices.Collect(maps.Keys(paths)), rule)
		op["requestBody"] = body
		if key := str(mapping["connector"]); key != "" {
			op["x-connector"] = key
			if key == "salesforce" {
				delete(op, "parameters")
			}
			mime := obj(obj(body["content"])["application/json"])
			data := obj(mime["schema"])
			var scheme M
			switch key {
			case "sap":
				if mapping["operation"] == "create" {
					obj(data["properties"])["BusinessPartnerCategory"] = M{"const": "2"}
					data["required"] = append(apiStrings(data["required"]), "BusinessPartnerCategory")
				}
			case "shopify":
				if mapping["operation"] == "update" {
					obj(data["properties"])["id"] = M{"type": "string"}
					data["required"] = append(apiStrings(data["required"]), "id")
				}
				mime["schema"] = apiObject(M{"query": M{"type": "string"}, "variables": apiObject(M{"input": data}, "input")}, "query", "variables")
				scheme = M{"type": "apiKey", "in": "header", "name": "X-Shopify-Access-Token"}
			case "woocommerce":
				scheme = M{"type": "http", "scheme": "basic"}
			}
			if scheme != nil {
				obj(a.components["securitySchemes"])[key] = scheme
				op["security"] = []M{{key: []string{}}}
			}
		}
	}
	a.hooks[name+".mapped"] = M{method: op}
}
