package main

import (
	"github.com/santhosh-tekuri/jsonschema/v6"
	"maps"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"sync"
)

var apiRoot string
var apiSchemaCache sync.Map
var apiUnavailable = fault(503, "schema-unavailable")
var apiSchemaInvalid = fault(422, "invalid-ngds-schema")
var apiInvalidProfile = fault(422, "invalid-profile-document")

type apiOffline struct{}

func (apiOffline) Load(string) (any, error) { return nil, apiSchemaInvalid }

func apiCompile(schema M, draft7 bool) (*jsonschema.Schema, error) {
	compiler := jsonschema.NewCompiler()
	compiler.UseLoader(apiOffline{})
	if draft7 {
		compiler.DefaultDraft(jsonschema.Draft7)
		compiler.AssertFormat()
	}
	const path = "https://duavia.invalid/schema.json"
	if err := compiler.AddResource(path, decode(jsonText(schema))); err != nil {
		return nil, apiSchemaInvalid
	}
	result, err := compiler.Compile(path)
	if err != nil {
		return nil, apiSchemaInvalid
	}
	return result, nil
}

func apiStandardSchema(name string) (*jsonschema.Schema, error) {
	if value, ok := apiSchemaCache.Load(name); ok {
		return value.(*jsonschema.Schema), nil
	}
	raw, err := os.ReadFile(filepath.Join(apiRoot, "standards", name))
	if err != nil {
		return nil, apiUnavailable
	}
	schema := obj(decode(raw))
	if schema == nil {
		return nil, apiUnavailable
	}
	if name == "fhir/fhir.schema.json" {
		schema = M{"oneOf": schema["oneOf"], "definitions": schema["definitions"], "$schema": "http://json-schema.org/draft-06/schema#"}
	}
	compiled, err := apiCompile(schema, name != "fhir/fhir.schema.json")
	if err != nil {
		return nil, apiUnavailable
	}
	apiSchemaCache.Store(name, compiled)
	return compiled, nil
}

func apiStandardJSON(format string, data M) (string, error) {
	var names []string
	var id any
	switch format {
	case "rosterdoc":
		names = []string{"oneroster-rostering.json", "oneroster-gradebook.json", "oneroster-resource.json"}
		if len(data) == 1 {
			for _, item := range data {
				id = obj(item)["sourcedId"]
			}
		}
	case "fhirjson":
		names = []string{"fhir/fhir.schema.json"}
		id = data["id"]
	case "epcisdoc":
		names = []string{"epcis-2.0.json"}
		id = data["eventID"]
		if data["type"] == "EPCISDocument" || data["type"] == "EPCISQueryDocument" {
			id = data["id"]
		}
	}
	for _, name := range names {
		validator, err := apiStandardSchema(name)
		if err != nil {
			return "", err
		}
		if validator.Validate(data) == nil {
			text, _ := id.(string)
			return text, nil
		}
	}
	return "", apiInvalidProfile
}

func apiInsuranceSchema(mapping M) (M, error) {
	if mapping["format"] != "ngds" {
		return apiInsurance[str(mapping["format"])], nil
	}
	text, ok := mapping["schema"].(string)
	if !ok || len(text) > 524288 {
		return nil, apiSchemaInvalid
	}
	schema, err := apiJSON([]byte(text))
	if err != nil {
		return nil, apiSchemaInvalid
	}
	return schema, nil
}

func apiColumns(schema M) (M, []string, error) {
	fields, required := M{}, []string{}
	var visit func(M, string, bool, int) error
	budget := 16384
	visit = func(node M, path string, mandatory bool, depth int) error {
		budget--
		if node == nil || depth > 64 || budget < 0 || len(path) > 512 || strings.Count(path, ".") >= 16 {
			return apiSchemaInvalid
		}
		if ref, ok := node["$ref"]; ok {
			if !strings.HasPrefix(str(ref), "#/") {
				return apiSchemaInvalid
			}
			value := schema
			for _, part := range strings.Split(str(ref)[2:], "/") {
				key := strings.ReplaceAll(strings.ReplaceAll(part, "~1", "/"), "~0", "~")
				value = obj(value[key])
			}
			return visit(value, path, mandatory, depth+1)
		}
		props, all := obj(node["properties"]), arr(node["allOf"])
		if len(props)+len(all) == 0 {
			if path == "" || len(fields) >= 4096 {
				return apiSchemaInvalid
			}
			kind := node["type"]
			for _, v := range arr(kind) {
				if v != "null" {
					kind = v
					break
				}
			}
			fields[path] = kind
			if mandatory {
				required = append(required, path)
			}
			return nil
		}
		for _, item := range all {
			if err := visit(obj(item), path, mandatory, depth+1); err != nil {
				return err
			}
		}
		for k, child := range props {
			if !apiExternalKey.MatchString(k) {
				return apiSchemaInvalid
			}
			needed := mandatory && slices.Contains(apiStrings(node["required"]), k)
			if err := visit(obj(child), strings.TrimPrefix(path+"."+k, "."), needed, depth+1); err != nil {
				return err
			}
		}
		return nil
	}
	err := visit(schema, "", true, 0)
	slices.Sort(required)
	return fields, slices.Compact(required), err
}

func apiDescribe(source any) (M, error) {
	schema, err := apiInsuranceSchema(M{"format": "ngds", "schema": source})
	if err != nil {
		return nil, err
	}
	if _, err = apiCompile(schema, true); err != nil {
		return nil, err
	}
	fields, required, err := apiColumns(schema)
	if err != nil {
		return nil, err
	}
	label := "ACORD NGDS · JSON Schema"
	if title := []rune(str(schema["title"])); len(title) > 0 {
		label = "ACORD NGDS · " + string(title[:min(96, len(title))])
	}
	return M{"label": label, "fields": slices.Sorted(maps.Keys(fields)), "required": required, "media": "application/json"}, nil
}
