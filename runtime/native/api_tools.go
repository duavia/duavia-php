package main

import (
	"maps"
	"slices"
	"strings"
)

func (s *Server) apiCursor(scope, conn string, context, value any) (any, error) {
	if value == nil {
		return nil, nil
	}
	raw, err := s.open(str(value))
	item := arr(decode(raw))
	if err != nil || len(item) != 3 || jsonText(item[0]) != jsonText([]string{scope, conn}) || jsonText(item[1]) != jsonText(context) {
		return nil, fault(400, "invalid-cursor")
	}
	return item[2], nil
}

func (s *Server) apiNext(scope, conn string, context, value any) any {
	if value == nil {
		return nil
	}
	return s.seal(jsonText([]any{[]string{scope, conn}, context, value}))
}

func apiLocalSchema(schema, schemas M) M {
	definitions := M{}
	var convert func(any) any
	convert = func(v any) any {
		if list := arr(v); list != nil {
			output := make([]any, len(list))
			for i, item := range list {
				output[i] = convert(item)
			}
			return output
		}
		m := obj(v)
		if m == nil {
			return v
		}
		if ref := str(m["$ref"]); ref != "" {
			name := strings.TrimPrefix(ref, "#/components/schemas/")
			if _, seen := definitions[name]; !seen {
				definitions[name] = M{}
				definitions[name] = convert(schemas[name])
			}
			return M{"$ref": "#/$defs/" + name}
		}
		result := M{}
		for key, value := range m {
			result[key] = convert(value)
		}
		return result
	}
	result := obj(convert(schema))
	if len(definitions) > 0 {
		result["$defs"] = definitions
	}
	return result
}

func apiArguments(op, components M, sandbox bool) M {
	fields := M{}
	required := []string{}
	schemas := obj(components["schemas"])
	for _, v := range arr(op["parameters"]) {
		p := obj(v)
		if p["$ref"] != nil {
			p = obj(obj(components["parameters"])[strings.TrimPrefix(str(p["$ref"]), "#/components/parameters/")])
		}
		name := str(p["name"])
		if sandbox && (name == "cursor" || name == "Idempotency-Key") {
			continue
		}
		if name == "Idempotency-Key" {
			name = "idempotency_key"
		}
		schema := p["schema"]
		if name == "IXL-Expected" {
			name = "expected"
			schema = obj(schema)["contentSchema"]
		}
		if p["content"] != nil {
			schema = obj(obj(p["content"])["application/json"])["schema"]
		}
		fields[name] = schema
		if yes(p["required"]) {
			required = append(required, name)
		}
	}
	if body := obj(op["requestBody"]); body != nil {
		model := obj(obj(obj(body["content"])["application/json"])["schema"])
		command := obj(schemas[strings.TrimPrefix(str(model["$ref"]), "#/components/schemas/")])
		maps.Copy(fields, obj(command["properties"]))
		required = append(required, apiStrings(command["required"])...)
	}
	return apiLocalSchema(apiObject(fields, required...), schemas)
}

func apiTools(spec M, sandbox bool) map[string]M {
	tools := map[string]M{}
	for path, v := range obj(spec["paths"]) {
		if !strings.HasPrefix(path, "/objects/") && (sandbox || path != "/requests/{request_id}") {
			continue
		}
		for verb, op := range obj(v) {
			read := verb == "get"
			name := str(obj(op)["operationId"])
			params := apiArguments(obj(op), obj(spec["components"]), sandbox)
			hints := M{"readOnlyHint": read, "destructiveHint": verb == "patch" || verb == "delete", "idempotentHint": true, "openWorldHint": !read}
			tools[name] = M{"name": name, "description": strings.ToUpper(verb) + " /api" + path, "annotations": hints, "inputSchema": params}
		}
	}
	return tools
}

func apiToolValid(tool, args M) bool {
	if args == nil {
		return false
	}
	schema, err := apiCompile(obj(tool["inputSchema"]), false)
	return err == nil && schema.Validate(args) == nil
}

func (s *Server) apiInvoke(scope, conn, name string, args M) (any, error) {
	if name == "requestStatus" {
		return apiRequestStatus(s.SQL, scope, conn, str(args["request_id"]))
	}
	key, op, _ := strings.Cut(name, ".")
	if op == "one" {
		return s.api("one", []any{scope, conn, key, args["external_id"]})
	}
	if op == "list" {
		context := []any{name, args["filters"], args["sort"]}
		cursor, err := s.apiCursor(scope, conn, context, args["cursor"])
		if err != nil {
			return nil, err
		}
		limit := 50
		if v, ok := args["limit"]; ok {
			limit = num(v)
		}
		value, err := s.api("scan", []any{scope, conn, key, args["filters"], args["sort"], cursor, limit})
		if err != nil {
			return nil, err
		}
		page := obj(value)
		return M{"items": page["items"], "next_cursor": s.apiNext(scope, conn, context, page["next"])}, nil
	}
	for _, k := range []string{"data", "expected"} {
		if args[k] == nil {
			args[k] = M{}
		}
	}
	if strings.Contains(str(args["idempotency_key"]), ",") {
		return nil, fault(422, "idempotency-key")
	}
	return s.api("receive", []any{scope, conn, args["idempotency_key"], key, op, args["external_id"], args["data"], args["expected"]})
}

func (s *Server) apiListTools(scope, conn string, params M, tools map[string]M) (M, error) {
	cursor, err := s.apiCursor(scope, conn, "tools/list", params["cursor"])
	if err != nil {
		return nil, err
	}
	list := []M{}
	page := M{}
	for _, name := range slices.Sorted(maps.Keys(tools)) {
		if name <= str(cursor) {
			continue
		}
		if len(list) == 50 {
			page["nextCursor"] = s.apiNext(scope, conn, "tools/list", list[49]["name"])
			break
		}
		list = append(list, tools[name])
	}
	page["tools"] = list
	return page, nil
}
