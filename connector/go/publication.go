package main

type destination struct {
	ID     string   `json:"id"`
	Read   []string `json:"read"`
	Send   []string `json:"send"`
	Export []string `json:"export"`
}

type eventPolicy struct {
	Skip         bool          `json:"skip"`
	Operation    string        `json:"operation"`
	Origin       *string       `json:"origin"`
	Destination  *string       `json:"destination"`
	Fields       []string      `json:"fields"`
	ExportFields []string      `json:"exportFields"`
	Targets      []destination `json:"targets"`
}

func (policy *eventPolicy) allowed(target destination) []string {
	if policy.Origin != nil && *policy.Origin == target.ID ||
		policy.Destination != nil && *policy.Destination != target.ID {
		return nil
	}
	groups := [][]string{target.Read, target.Send}
	if policy.Operation == "export" {
		groups = append(groups, policy.ExportFields, target.Export)
	}
	hits := make(map[string]int, len(policy.Fields))
	for index, group := range groups {
		for _, field := range group {
			if hits[field] == index {
				hits[field]++
			}
		}
	}
	var fields []string
	identified := false
	for _, field := range policy.Fields {
		if hits[field] == len(groups) {
			fields = append(fields, field)
			identified = identified || field == "id"
			delete(hits, field)
		}
	}
	if !identified {
		return nil
	}
	return fields
}

func (o *output) plan(id string, row int) error {
	var policy eventPolicy
	request := map[string]any{"type": "event", "id": id, "file": o.file, "pos": o.pos, "row": row}
	if err := o.wire.call(request, &policy); err != nil {
		return err
	}
	if policy.Skip {
		return nil
	}
	if policy.Operation == "" || policy.Fields == nil || policy.Targets == nil ||
		policy.Operation == "export" && policy.ExportFields == nil {
		return errProtocol
	}
	for _, target := range policy.Targets {
		if target.ID == "" || target.Read == nil || target.Send == nil ||
			policy.Operation == "export" && target.Export == nil {
			return errProtocol
		}
		if fields := policy.allowed(target); len(fields) > 0 {
			if err := o.wire.confirm(map[string]any{"type": "emit", "id": target.ID, "fields": fields}); err != nil {
				return err
			}
		}
	}
	return o.wire.confirm(map[string]string{"type": "planned"})
}
