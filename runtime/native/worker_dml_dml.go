package main

import (
	"maps"
	"slices"
)

func (w *workerMutation) dml() error {
	links := w.model.links
	changes, err := w.bindings(links)
	if err != nil {
		return err
	}
	root := str(w.def["root"])
	identity, cols, err := w.identity()
	if err != nil {
		return err
	}
	if w.op == "create" {
		maps.Copy(changes[root], identity)
		id, err := w.insert(root, changes[root], cols[0])
		if err != nil {
			return err
		}
		if id == "" {
			return fault(409, "missing-key")
		}
		identity[cols[0]] = id
		w.local = jsonText([]string{id})
	}
	tables, keys := []string{root}, map[string]M{root: identity}
	for _, link := range links {
		if !link.owned {
			continue
		}
		keys[link.table] = M{}
		for i, right := range link.right {
			value := keys[link.parent][link.left[i]]
			if value == nil {
				return fault(422, "missing-key")
			}
			keys[link.table][right] = value
		}
		tables = append(tables, link.table)
	}
	if w.op == "delete" {
		slices.Reverse(tables)
	}
	for _, table := range tables {
		if w.op == "create" {
			if table == root {
				continue
			}
			maps.Copy(changes[table], keys[table])
			if _, err = w.insert(table, changes[table], ""); err != nil {
				return err
			}
		} else if err = w.change(table, keys[table], changes[table]); err != nil {
			return err
		}
	}
	return nil
}
