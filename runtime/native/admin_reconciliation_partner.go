package main

import (
	"context"
	"errors"
	"github.com/go-sql-driver/mysql"
	"net/url"
	"strings"
)

func (s *Server) partnerPage(ctx context.Context, db DB, run M, c admComparison, cursor any) (any, error) {
	settings, err := admSettings(db)
	if err != nil {
		return nil, err
	}
	_, secret, err := s.workerSecret(run, "outbound")
	if err != nil {
		return nil, err
	}
	if secret == "" {
		return nil, fault(403, "outbound-credential")
	}
	address := c.base + str(run["path"]) + "?limit=100"
	if cursor != nil {
		address += "&cursor=" + url.QueryEscape(str(cursor))
	}
	headers := M{"Accept": "application/json", "Accept-Encoding": "identity", "Authorization": "Bearer " + secret,
		"IXL-Correlation-Id": run["run_id"]}
	res, err := s.workerFetch(ctx, nil, "GET", address, headers, nil, 4*1024*1024,
		num(settings["connect_seconds"]), num(settings["timeout_seconds"]), workerExternal)
	if err != nil {
		if res["error"] == "too-large" {
			return nil, fault(422, "partner-size")
		}
		return nil, err
	}
	if num(res["status"]) != 200 {
		return nil, fault(502, "http-"+str(res["status"]))
	}
	media, _, _ := strings.Cut(str(obj(res["headers"])["content-type"]), ";")
	if !strings.EqualFold(strings.TrimSpace(media), "application/json") {
		return nil, fault(422, "partner-response")
	}
	raw, _ := res["body"].([]byte)
	page, err := apiJSON(raw)
	items, ok := page["items"].([]any)
	after, exists := page["next_cursor"]
	if err != nil || !ok || len(items) > 100 || !exists {
		return nil, fault(422, "partner-response")
	}
	if after != nil && (len(items) == 0 || !apiID(after, 8192) || after == cursor) {
		return nil, fault(422, "partner-cursor")
	}
	for _, item := range items {
		row := obj(item)
		if !apiID(row["id"], 160) {
			return nil, fault(422, "invalid-id")
		}
		selected := M{}
		for _, name := range c.fields {
			if value, present := row[name]; present {
				if obj(value) != nil || arr(value) != nil {
					return nil, fault(422, "partner-response")
				}
				selected[name] = value
			}
		}
		err = exec(db, `INSERT INTO ixl_reconciliation_rows(run_id,external_id,payload,reason)
            VALUES(?,?,?,'localMissing')`, run["run_id"], row["id"], s.seal(jsonText(selected)))
		if err != nil {
			var dupe *mysql.MySQLError
			if errors.As(err, &dupe) && dupe.Number == 1062 {
				return nil, fault(422, "partner-duplicate")
			}
			return nil, err
		}
	}
	run["partner_count"] = num(run["partner_count"]) + len(items)
	return after, nil
}
