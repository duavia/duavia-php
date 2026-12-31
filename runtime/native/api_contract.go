package main

import (
	"maps"
	"os"
	"path/filepath"
	"slices"
)

type apiSpec struct {
	paths, schemas, hooks, components, destination M
	published, received, items                     []M
}

var apiErrors = map[string]string{
	"400": "Syntax error", "401": "Authentication required", "403": "Operation denied", "404": "Unknown resource",
	"409": "Conflict", "413": "Payload too large", "422": "Invalid command", "429": "Rate limit", "503": "Service unavailable",
}
var apiSigned = []string{"Idempotency-Key", "Content-Digest", "Signature-Input", "Signature"}

func (a *apiSpec) define(name string, schema M) M {
	a.schemas[name] = schema
	return apiRef(name)
}

func (a *apiSpec) route(verb, path, name string, schema M, names ...string) M {
	params := []M{}
	responses := M{}
	for _, k := range names {
		params = append(params, apiParam(k))
	}
	for code := range apiErrors {
		responses[code] = M{"$ref": "#/components/responses/Error" + code}
	}
	op := M{"operationId": name, "responses": responses}
	if verb == "get" {
		responses["200"] = M{"description": "OK", "content": apiContent(schema)}
	} else {
		if schema != nil {
			op["requestBody"] = apiPayload(schema)
		}
		if !slices.Contains(names, "Idempotency-Key") {
			params = append(params, apiParam("Idempotency-Key"))
		}
		headers := M{"Location": M{"$ref": "#/components/headers/Location"}, "Retry-After": M{"$ref": "#/components/headers/Retry-After"}}
		responses["202"] = M{"description": "Durably recorded", "headers": headers, "content": apiContent(apiRef("RequestResult"))}
	}
	op["parameters"] = params
	if a.paths[path] == nil {
		a.paths[path] = M{}
	}
	obj(a.paths[path])[verb] = op
	return op
}

func (a *apiSpec) hook(name string, schema M) {
	params := []M{}
	for _, k := range apiSigned {
		params = append(params, apiParam(k))
	}
	a.hooks[name] = M{"post": M{"parameters": params, "requestBody": apiPayload(schema), "responses": M{"2XX": M{"description": "Accepted by recipient"}}}}
}

func (a *apiSpec) finish() {
	status := obj(a.schemas["RequestResult"])
	if len(a.items) > 0 {
		a.route("get", "/exports", "listExports", apiPage(apiRef("Export")), "limit", "cursor")
		a.route("get", "/exports/{batch_id}", "getExport", apiRef("Export"), "batch_id")
		a.route("get", "/exports/{batch_id}/items", "exportItems", apiPage(M{"anyOf": a.items}), "batch_id", "limit", "cursor")
	} else {
		delete(a.schemas, "Export")
		delete(obj(status["properties"]), "batch_id")
	}
	if len(a.published) > 0 && (str(a.destination["destination"]) != "" || str(a.destination["topic_arn"]) != "") {
		a.hook("outbound", M{"oneOf": a.published})
	}
	if len(a.received) > 0 {
		a.route("post", "/webhooks/inbound", "receiveEvent", M{"oneOf": a.received}, apiSigned...)
	}
	if len(a.received)+len(a.items) > 0 {
		a.route("get", "/requests/{request_id}", "requestStatus", apiRef("RequestResult"), "request_id")
		if str(a.destination["callback"]) != "" {
			fields := maps.Clone(obj(status["properties"]))
			fields["delivery_id"] = apiRef("Identifier")
			a.hook("result", apiObject(fields, append(apiStrings(status["required"]), "delivery_id")...))
		}
	} else {
		delete(a.schemas, "RequestResult")
	}
}

func (s *Server) apiContract(scope, conn string) (M, error) {
	raw, err := os.ReadFile(filepath.Join(s.Root, "contracts", "http.json"))
	if err != nil {
		return nil, err
	}
	components, err := apiJSON(raw)
	if err != nil {
		return nil, err
	}
	destination, err := one(s.SQL, `SELECT destination,callback,topic_arn,queue_url FROM ixl_connections
        WHERE scope_id=? AND connection_id=? AND status='active'`, scope, conn)
	if err != nil {
		return nil, err
	}
	if destination == nil {
		return nil, fault(403, "denied")
	}
	a := apiSpec{paths: M{}, schemas: obj(components["schemas"]), hooks: M{}, components: components, destination: destination}
	errors := M{}
	for code, desc := range apiErrors {
		entry := M{"description": desc, "content": M{"application/problem+json": M{"schema": apiRef("Problem")}}}
		if code == "429" || code == "503" {
			entry["headers"] = M{"Retry-After": M{"$ref": "#/components/headers/Retry-After"}}
		}
		errors["Error"+code] = entry
	}
	components["responses"] = errors
	a.route("get", "/openapi.json", "contract", M{"type": "object"})
	grants, err := rows(s.SQL, `SELECT p.object_key,p.operation,p.direction,p.fields,p.masks,p.record_filter
        FROM ixl_permissions p JOIN ixl_objects o USING(object_key)
        WHERE p.scope_id=? AND p.connection_id=? AND o.status='active' ORDER BY p.object_key`, scope, conn)
	if err != nil {
		return nil, err
	}
	grouped := map[string]map[string]M{}
	for _, row := range grants {
		key := str(row["object_key"])
		if grouped[key] == nil {
			grouped[key] = map[string]M{}
		}
		grouped[key][str(row["direction"])+"."+str(row["operation"])] = row
	}
	for _, key := range slices.Sorted(maps.Keys(grouped)) {
		def, err := apiDefinition(s.SQL, key)
		if err != nil {
			return nil, err
		}
		routes, err := rows(s.SQL, `SELECT object_key,direction,operation,method,path,fields,format,root
            FROM ixl_rest_mappings WHERE scope_id=? AND connection_id=? AND object_key=?`, scope, conn, key)
		if err != nil {
			return nil, err
		}
		mapped := map[string]M{}
		for _, r := range routes {
			mapped[str(r["direction"])+"."+str(r["operation"])] = apiUnpack(r)
		}
		a.object(def, grouped[key], mapped)
	}
	a.finish()
	result := M{"openapi": "3.1.1", "jsonSchemaDialect": "https://spec.openapis.org/oas/3.1/dialect/base",
		"info": M{"title": "Duavia IXL", "version": "1"}, "security": []M{{"bearer": []string{}}},
		"servers": []M{{"url": "/api"}}, "components": components, "paths": a.paths}
	if len(a.hooks) > 0 {
		result["webhooks"] = a.hooks
	}
	return result, nil
}
