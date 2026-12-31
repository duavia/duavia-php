package main

import (
	"errors"
	"maps"
	"regexp"
	"slices"
	"strings"
)

func apiSDK(spec M, language string) (M, error) {
	template, ok := apiTemplates[language]
	if !ok {
		return nil, fault(422, "invalid-language")
	}
	methods := []string{}
	used := map[string]bool{}
	paths := obj(spec["paths"])
	pathName := regexp.MustCompile(`^/[A-Za-z0-9_./{}-]+$`)
	opName := regexp.MustCompile(`^[a-zA-Z][a-zA-Z0-9_.]*$`)
	for _, path := range slices.Sorted(maps.Keys(paths)) {
		if !pathName.MatchString(path) || strings.Contains(path, "..") || strings.Contains(path, "//") {
			return nil, fault(422, "invalid-path")
		}
		ops := obj(paths[path])
		for _, verb := range slices.Sorted(maps.Keys(ops)) {
			op := obj(ops[verb])
			id := str(op["operationId"])
			if !opName.MatchString(id) {
				return nil, fault(422, "invalid-operation")
			}
			name := "api_" + strings.ReplaceAll(id, ".", "_")
			for used[strings.ToLower(name)] {
				name += "_"
			}
			used[strings.ToLower(name)] = true
			key, media := "", ""
			if _, tail, ok := strings.Cut(path, "{"); ok {
				key, _, _ = strings.Cut(tail, "}")
			}
			body := obj(obj(op["requestBody"])["content"])
			if len(body) > 0 {
				media = slices.Sorted(maps.Keys(body))[0]
			}
			args := strings.Join([]string{jsonText(strings.ToUpper(verb)), jsonText(path), jsonText(key), jsonText(media)}, ", ")
			methods = append(methods, strings.NewReplacer("@name", name, "@args", args).Replace(template.method))
		}
	}
	source := strings.TrimSpace(strings.ReplaceAll(template.source, "@methods", strings.Join(methods, "\n"))) + "\n"
	return M{"filename": template.file, "content": source}, nil
}

func (s *Server) apiHistory(scope, conn string, page M) (M, error) {
	limit := min(num(page["limit"]), 50)
	if limit < 1 {
		return nil, fault(422, "invalid-limit")
	}
	after, err := s.apiCursor(scope, conn, "portal/history", page["cursor"])
	if err != nil {
		return nil, err
	}
	query := `SELECT d.delivery_id,d.object_key,d.event_id,d.request_id,d.status,d.attempt_no,
        d.created_at,d.updated_at,d.cdc_order,o.operation,o.data,i.operation AS callback
        FROM ixl_deliveries d
        LEFT JOIN ixl_outbox o ON o.scope_id=d.scope_id AND o.event_id=d.event_id
        LEFT JOIN ixl_inbox i ON i.scope_id=d.scope_id AND i.connection_id=d.destination_id AND i.request_id=d.request_id
        WHERE d.scope_id=? AND d.destination_id=?`
	params := []any{scope, conn}
	if after != nil {
		query += " AND d.cdc_order<?"
		params = append(params, after)
	}
	records, err := rows(s.SQL, query+" ORDER BY d.cdc_order DESC LIMIT ?", append(params, limit+1)...)
	if err != nil {
		return nil, err
	}
	var next any
	if len(records) > limit {
		next = s.apiNext(scope, conn, "portal/history", records[limit-1]["cdc_order"])
		records = records[:limit]
	}
	items := []M{}
	for _, row := range records {
		key := str(row["object_key"])
		if row["request_id"] != nil {
			fields, _, err := apiGrantRule(s.SQL, scope, conn, key, "inbound", str(row["callback"]))
			if err != nil {
				return nil, err
			}
			if fields == nil || row["callback"] == nil {
				continue
			}
			row["operation"] = row["callback"]
		} else {
			data := obj(decode(row["data"]))
			if data == nil {
				continue
			}
			def, err := apiDefinition(s.SQL, key)
			if err != nil {
				var f *Fault
				if errors.As(err, &f) && f.Status == 404 {
					continue
				}
				return nil, err
			}
			row["scope_id"] = scope
			_, targets, err := workerTargets(s.SQL, row, data)
			if err != nil {
				return nil, err
			}
			if !slices.Contains(workerAllowed(row, def, obj(targets[conn]["acl"])), "id") {
				continue
			}
		}
		item := M{}
		for _, k := range []string{"delivery_id", "object_key", "event_id", "request_id", "status", "attempt_no", "operation"} {
			item[k] = row[k]
		}
		for _, k := range []string{"created_at", "updated_at"} {
			item[k] = strings.Replace(str(row[k]), " ", "T", 1) + "Z"
		}
		items = append(items, item)
	}
	return M{"items": items, "next_cursor": next}, nil
}

func (s *Server) apiSandbox(scope, conn string, tools map[string]M, item M) (M, error) {
	deny := func(code string) M { return M{"allowed": false, "conflict": false, "code": code, "fields": []string{}} }
	name := str(item["name"])
	if tools[name] == nil {
		return deny("denied"), nil
	}
	args := obj(item["arguments"])
	if _, present := item["arguments"]; !present {
		args = M{}
	}
	if !apiToolValid(tools[name], args) {
		return deny("invalid-arguments"), nil
	}
	key, op, _ := strings.Cut(name, ".")
	if op == "one" || op == "list" {
		op = "read"
	}
	body := M{"object_key": key, "operation": op}
	for _, k := range []string{"external_id", "data", "expected", "filters"} {
		if value, ok := args[k]; ok {
			body[k] = value
		}
	}
	return s.apiPreview(scope, conn, body)
}
