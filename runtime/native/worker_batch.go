package main

import "strings"

func workerBatch(tx *workerTx, model *shape, batch []M, changed *bool) error {
	args := []any{model.key}
	for _, item := range batch {
		args = append(args, item["scope"], obj(item["data"])["id"])
	}
	pairs := strings.Repeat("(?,?),", len(batch))
	match:="(scope_id,local_key) IN ("+pairs[:len(pairs)-1]+")"
	if mysql40() {
		match="("+strings.TrimSuffix(strings.Repeat("(scope_id=? AND local_key=?) OR ",len(batch))," OR ")+")"
	}
	prior, err := rows(tx, "SELECT scope_id,local_key,data FROM ixl_source_rows WHERE object_key=? AND "+match+" FOR UPDATE", args...)
	if err != nil {
		return err
	}
	old := map[workerPair]M{}
	for _, entry := range prior {
		data := obj(decode(entry["data"]))
		if data == nil {
			return fault(409, "source-row")
		}
		old[workerPair{str(entry["scope_id"]), str(entry["local_key"])}] = data
	}
	for _, item := range batch {
		next := obj(item["data"])
		scope := str(item["scope"])
		prev := old[workerPair{scope, str(next["id"])}]
		if jsonText(prev) == jsonText(next) {
			continue
		}
		if err = workerSourceChange(tx, model.def, scope, prev, next, nil, nil, nil); err != nil {
			return err
		}
		*changed = true
	}
	return nil
}
