package main

import (
	"encoding/json"
	"html"
	"maps"
	"regexp"
	"slices"
	"strings"
)

func references(value any, refs map[string]bool) {
	switch item := value.(type) {
	case Map:
		for k, v := range item {
			if k == "$ref" {
				refs[v.(string)] = true
			} else {
				references(v, refs)
			}
		}
	case []any:
		for _, v := range item {
			references(v, refs)
		}
	}
}

func store(name string, schema Map) {
	refs := map[string]bool{}
	references(schema, refs)
	for ref := range refs {
		expect(strings.HasPrefix(ref, "#/definitions/") && schema["definitions"].(Map)[strings.TrimPrefix(ref, "#/definitions/")] != nil, "invalid reference in "+name)
	}
	save(name, encode(schema))
}

func documents() {
	const url = gs1 + "epcis-json-schema.json"
	var schema Map
	check(json.Unmarshal(fetch(url, "", 16<<20), &schema))
	expect(schema["$id"] == url, "unexpected EPCIS version")
	store("epcis-2.0.json", schema)
	re := regexp.MustCompile(`(?s)<pre\b[^>]*>\s*(\{\s*"openapi"\s*:\s*"3\.1\.0".*?\})\s*</pre>`)
	for _, service := range []string{"rostering", "gradebook", "resource"} {
		source := "https://www.imsglobal.org/spec/oneroster/v1p2/" + service + "/bind/rest"
		blocks := re.FindAllSubmatch(fetch(source, "", 16<<20), -1)
		expect(len(blocks) == 1, "missing OneRoster document")
		var doc Map
		check(json.Unmarshal([]byte(html.UnescapeString(string(blocks[0][1]))), &doc))
		info := doc["info"].(Map)
		expect(info["version"] == "1.2", "unexpected OneRoster version")
		refs := map[string]bool{}
		references(doc["paths"], refs)
		expect(len(refs) > 0, "missing OneRoster payloads")
		roots := []Map{}
		for _, ref := range slices.Sorted(maps.Keys(refs)) {
			roots = append(roots, Map{"$ref": ref})
		}
		store("oneroster-"+service+".json", Map{
			"$schema": "https://json-schema.org/draft/2020-12/schema", "title": "OneRoster 1.2 " + service,
			"source": source, "license": info["license"], "definitions": doc["components"].(Map)["schemas"], "anyOf": roots,
		})
	}
}
