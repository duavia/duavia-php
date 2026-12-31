package main

import "time"

func (w *workerMutation) identity() (M, []string, error) {
	values := arr(decode(w.local))
	keys, cols := M{}, w.model.identity
	if w.model.tenant != "" {
		keys[w.model.tenant] = w.scope
	}
	if w.op == "create" {
		if len(cols) != 1 {
			return nil, nil, fault(422, "create-key")
		}
	} else {
		if len(values) != len(cols) {
			return nil, nil, fault(422, "invalid-local-id")
		}
		for i, key := range cols {
			keys[key] = values[i]
		}
	}
	return keys, cols, nil
}

func (w *workerMutation) reference(field M, value any, changes map[string]M) error {
	found := w.model.reference(field)
	table := found.parent
	if changes[table] == nil {
		return fault(422, "reference-key")
	}
	keys, values := M{}, arr(decode(value))
	index := 0
	for i, right := range found.right {
		if right == w.model.tenants[found.table] {
			keys[right] = w.scope
			continue
		}
		if value != nil {
			if index >= len(values) {
				return fault(422, "reference-key")
			}
			keys[right] = values[index]
			index++
		}
		changes[table][found.left[i]] = keys[right]
	}
	if value == nil {
		return nil
	}
	if index != len(values) {
		return fault(422, "reference-key")
	}
	ok, err := w.lookup(found.table, keys)
	if err != nil {
		return err
	}
	return require(ok, "reference-not-found")
}

type workerDate string

func (w *workerMutation) bindings(links []relation) (map[string]M, error) {
	changes := map[string]M{str(w.def["root"]): {}}
	for _, link := range links {
		if link.owned {
			changes[link.table] = M{}
		}
	}
	fields := apiFields(w.def)
	for key, value := range w.data {
		field := fields[key]
		if field["mapping"] != nil {
			if err := w.reference(field, value, changes); err != nil {
				return nil, err
			}
			continue
		}
		table, col := pathParts(w.model.binding(field, "write"))
		if changes[table] == nil {
			return nil, fault(403, "read-only")
		}
		if value != nil {
			switch field["type"] {
			case "date":
				value = workerDate(str(value))
			case "datetime":
				parsed, err := time.Parse(time.RFC3339Nano, str(value))
				if err != nil {
					return nil, fault(422, "invalid-datetime")
				}
				value = parsed.UTC()
			case "integer":
				value = str(value)
			}
		}
		changes[table][col] = value
	}
	return changes, nil
}
