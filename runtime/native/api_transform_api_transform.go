package main

import (
	"encoding/json"
	"maps"
)

func apiTransform(mapping, data, definition M) (M, error) {
	rules := obj(mapping["transforms"])
	if len(rules) == 0 {
		return data, nil
	}
	protected := M{}
	for k, item := range rules {
		if op := str(obj(item)["op"]); op == "mask" || op == "redact" {
			protected[k] = item
		}
	}
	inbound := mapping["direction"] == "inbound"
	if inbound && len(protected) > 0 {
		return nil, apiTransformFault
	}
	values := apiApplyMasks(protected, data)
	result := maps.Clone(values)
	fields := apiFields(definition)
	for k, item := range rules {
		if values[k] == nil || protected[k] != nil {
			continue
		}
		converted, err := apiConvert(obj(item), values[k], values, fields[k], inbound)
		if err != nil {
			return nil, err
		}
		switch fields[k]["type"] {
		case "integer":
			n, err := apiNumber(converted)
			if err != nil || !n.IsInt() || n.Num().BitLen() > 64 {
				return nil, apiTransformFault
			}
			converted = json.Number(n.Num().String())
		case "boolean":
			if str(converted) != "true" && str(converted) != "false" {
				return nil, apiTransformFault
			}
			converted = str(converted) == "true"
		}
		result[k] = converted
	}
	return result, nil
}
