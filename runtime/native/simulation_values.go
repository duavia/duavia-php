package main

import (
	"encoding/json"
	"maps"
)

func (c *scenario) values(key string) (M, error) {
	raw := c.body[key]
	if raw == nil {
		return M{}, nil
	}
	if obj(raw) == nil {
		return nil, fault(422, "invalid-fields")
	}
	v := maps.Clone(obj(raw))
	fields := apiFields(c.def)
	for k, x := range v {
		f := fields[k]
		if f == nil {
			return nil, fault(422, "invalid-fields")
		}
		if yes(c.body["form"]) && f["type"] == "integer" {
			if text, ok := x.(string); ok {
				if !admMatches("-?[0-9]{1,20}", text) || !json.Valid([]byte(text)) {
					return nil, fault(422, "invalid-"+k)
				}
				x = json.Number(text)
			}
		}
		if e := apiValidate(f, x); e != nil {
			return nil, e
		}
		v[k] = apiNormalized(f, x)
	}
	return v, nil
}
