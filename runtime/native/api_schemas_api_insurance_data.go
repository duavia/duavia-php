package main

import (
	"encoding/json"
	"strings"
)

func apiInsuranceData(mapping, data M, inbound bool) (M, error) {
	schema, err := apiInsuranceSchema(mapping)
	if err != nil {
		return nil, err
	}
	fields, _, err := apiColumns(schema)
	if err != nil {
		return nil, err
	}
	check, err := apiCompile(schema, true)
	if err != nil {
		return nil, err
	}
	flat := M{}
	for _, path := range obj(mapping["fields"]) {
		names := strings.Split(str(path), ".")
		node := data
		for _, name := range names[:len(names)-1] {
			node = obj(node[name])
		}
		k := names[len(names)-1]
		value, ok := node[k]
		if !ok {
			continue
		}
		if inbound {
			if obj(value) != nil || arr(value) != nil {
				value = jsonText(value)
			}
			if n, ok := value.(json.Number); ok && strings.ContainsAny(n.String(), ".eE") {
				value = n.String()
			}
			flat[str(path)] = value
		} else if text, ok := value.(string); ok {
			switch fields[str(path)] {
			case "array", "object", "integer", "number":
				if !json.Valid([]byte(text)) {
					return nil, apiInvalidProfile
				}
				node[k] = decode(text)
			}
		}
	}
	if check.Validate(data) != nil {
		return nil, fault(422, "invalid-ngds-document")
	}
	if inbound {
		return flat, nil
	}
	return data, nil
}
