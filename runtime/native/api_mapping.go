package main

import (
	"encoding/json"
	"regexp"
	"strings"
)

var apiExternalKey = regexp.MustCompile(`^[A-Za-z_][A-Za-z0-9_-]*$`)
var apiFieldError = fault(422, "invalid-fields")

func apiUnpack(row M) M {
	stored := obj(decode(row["fields"]))
	row["fields"] = stored
	if obj(stored["compiled"]) != nil || row["format"] == "ngds" {
		row["fields"] = stored["paths"]
		for _, k := range []string{"schema", "connector", "transforms", "compiled"} {
			if value, ok := stored[k]; ok {
				row[k] = value
			}
		}
	}
	return row
}

func apiMapping(db DB, scope, conn, key, direction, op string) (M, error) {
	row, err := one(db, `SELECT object_key,direction,operation,method,path,fields,format,root
        FROM ixl_rest_mappings WHERE scope_id=? AND connection_id=? AND object_key=?
        AND direction=? AND operation=?`, scope, conn, key, direction, op)
	if row == nil || err != nil {
		return nil, err
	}
	return apiUnpack(row), nil
}

func apiTree(fields M) (M, error) {
	tree := M{}
	for k, path := range fields {
		parts := strings.Split(str(path), ".")
		if len(parts) > 16 || len(str(path)) > 512 {
			return nil, apiFieldError
		}
		node := tree
		for i, p := range parts {
			if !apiExternalKey.MatchString(p) {
				return nil, apiFieldError
			}
			if i == len(parts)-1 {
				if _, exists := node[p]; exists {
					return nil, apiFieldError
				}
				node[p] = k
			} else {
				if node[p] == nil {
					node[p] = M{}
				}
				node = obj(node[p])
				if node == nil {
					return nil, apiFieldError
				}
			}
		}
	}
	return tree, nil
}

func apiBuild(tree, data M) (M, error) {
	values := M{}
	for part, branch := range tree {
		if sub := obj(branch); sub != nil {
			nested, err := apiBuild(sub, data)
			if err != nil {
				return nil, err
			}
			values[part] = nested
		} else {
			v, ok := data[str(branch)]
			if !ok {
				return nil, apiFieldError
			}
			values[part] = v
		}
	}
	return values, nil
}

func apiExtract(tree, payload, result M) error {
	if payload == nil {
		return apiFieldError
	}
	for path, v := range payload {
		branch, ok := tree[path]
		if !ok {
			return apiFieldError
		}
		if sub := obj(branch); sub != nil {
			if err := apiExtract(sub, obj(v), result); err != nil {
				return err
			}
		} else {
			result[str(branch)] = v
		}
	}
	return nil
}

func apiEnvelope(mapping, data M) (M, error) {
	event := obj(mapping["event"])
	body := M{"data": data}
	for _, k := range []string{"event_id", "root_event_id", "delivery_id", "correlation_id", "operation", "object_key", "batch_id"} {
		if k == "batch_id" && event["operation"] != "export" && event[k] == nil {
			continue
		}
		if !apiID(event[k], 96) {
			return nil, fault(422, "invalid-id")
		}
		body[k] = event[k]
	}
	if !apiID(data["id"], 160) || body["object_key"] != mapping["object_key"] || body["operation"] != mapping["operation"] {
		return nil, fault(422, "event-operation")
	}
	expected := M{}
	for k, v := range obj(event["expected"]) {
		if path, ok := obj(mapping["fields"])[k]; ok {
			expected[str(path)] = v
		}
	}
	if len(expected) > 0 {
		body["expected"] = expected
	}
	return body, nil
}

func apiEncode(mapping, data M) ([]byte, string, error) {
	values, err := apiTransform(mapping, data, nil)
	if err != nil {
		return nil, "", err
	}
	tree, err := apiTree(obj(mapping["fields"]))
	if err != nil {
		return nil, "", err
	}
	body, err := apiBuild(tree, values)
	if err != nil {
		return nil, "", err
	}
	op := str(mapping["operation"])
	switch mapping["connector"] {
	case "shopify":
		method := "customerCreate"
		if op == "update" {
			method = "customerUpdate"
			remote := strings.TrimPrefix(str(mapping["remote"]), "gid://shopify/Customer/")
			if !regexp.MustCompile(`^[0-9]{1,32}$`).MatchString(remote) {
				return nil, "", fault(422, "connector-id")
			}
			body["id"] = "gid://shopify/Customer/" + remote
		}
		body = M{"query": "mutation($input:CustomerInput!){" + method + "(input:$input){customer{id} userErrors{field message}}}", "variables": M{"input": body}}
	case "sap":
		if op == "create" {
			body["BusinessPartnerCategory"] = "2"
		}
	}
	format := str(mapping["format"])
	var raw []byte
	switch format {
	case "ixl":
		body, err = apiEnvelope(mapping, body)
		if err == nil {
			raw, err = json.Marshal(body)
		}
	case "json":
		raw, err = json.Marshal(body)
	case "xml":
		raw, err = apiWriteXML(str(mapping["root"]), body)
	case "msgpack":
		raw, err = apiPack(body)
	default:
		raw, err = apiProfileWrite(mapping, body)
	}
	if err != nil {
		return nil, "", err
	}
	if len(raw) > 1048576 {
		return nil, "", fault(413, "mapped-size")
	}
	return raw, apiMedia(format), nil
}
