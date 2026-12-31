package main

import (
	"context"
	"net/url"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"time"
)

const admReviewQueue = ` FROM ixl_business_reviews r JOIN ixl_inbox i ON i.request_id=r.request_id AND i.scope_id=r.scope_id
    JOIN ixl_connections c ON c.scope_id=i.scope_id AND c.connection_id=i.connection_id
    WHERE r.scope_id=? AND r.status='pending' AND i.status='pending'`

var admWrites = []string{"create", "update", "delete"}

func (a admRequest) reviewDetail(id string) (M, error) {
	row, err := one(a.db, "SELECT i.object_key,i.operation,i.data,i.expected,r.before_data"+admReviewQueue+
		" AND r.request_id=?", a.scope, id)
	if err != nil {
		return nil, err
	}
	if row == nil {
		return nil, fault(409, "conflict")
	}
	data, before := obj(decode(row["data"])), obj(decode(row["before_data"]))
	current := M{}
	if len(before) > 0 {
		def, err := one(a.db, "SELECT definition FROM ixl_objects WHERE object_key=? AND definition IS NOT NULL", row["object_key"])
		if err != nil {
			return nil, err
		}
		for key, f := range apiFields(obj(decode(def["definition"]))) {
			_, changed := data[key]
			if v, ok := before[key]; ok && f["mapping"] == nil && !yes(f["internal"]) && (changed || row["operation"] == "delete") {
				current[key] = v
			}
		}
	}
	return M{"data": data, "current": current, "expected": decode(row["expected"])}, nil
}

func (a admRequest) businessList() (M, error) {
	if id := admText(a.body["request_id"]); id != "" {
		return a.reviewDetail(id)
	}
	count, err := one(a.db, "SELECT COUNT(*) AS n"+admReviewQueue, a.scope)
	if err != nil {
		return nil, err
	}
	if yes(a.body["reviews"]) {
		page := a.body["page"]
		admCheck(page == nil || admNumber(page, 0, 1000000), "page")
		items, err := rows(a.db, `SELECT r.request_id,i.object_key,i.operation,c.connection_key,i.external_id,r.created_at`+
			admReviewQueue+" ORDER BY r.created_at,r.request_id LIMIT 25 OFFSET ?", a.scope, num(page)*25)
		return M{"count": count["n"], "reviews": items}, err
	}
	routes, err := rows(a.db, "SELECT object_key,operation,mode,target,route_id FROM ixl_business_routes WHERE scope_id=?", a.scope)
	if err != nil {
		return nil, err
	}
	entries := map[[2]string]M{}
	for _, row := range routes {
		entries[[2]string{str(row["object_key"]), str(row["operation"])}] = row
	}
	models, err := rows(a.db, `SELECT object_key,definition FROM ixl_objects WHERE definition IS NOT NULL
        AND status IN ('active','paused') ORDER BY object_key`)
	if err != nil {
		return nil, err
	}
	items := []M{}
	for _, row := range models {
		key, def := str(row["object_key"]), obj(decode(row["definition"]))
		if !yes(def["writesConfirmed"]) {
			continue
		}
		for _, op := range admWrites {
			if apiOps(def, op) == nil {
				continue
			}
			route := entries[[2]string{key, op}]
			if route == nil {
				route = M{"object_key": key, "operation": op, "mode": "sql"}
			}
			items = append(items, route)
		}
	}
	plugins := []string{}
	files, err := os.ReadDir(filepath.Join(a.Home, "plugins"))
	if err != nil && !os.IsNotExist(err) {
		return nil, err
	}
	for _, file := range files {
		if _, err := a.workerPlugin(file.Name()); err == nil {
			plugins = append(plugins, file.Name())
		}
	}
	return M{"count": count["n"], "routes": items, "plugins": plugins, "procedures": obj(a.Config["source"])["driver"] != "sqlite"}, nil
}

func (a admRequest) businessChange() error {
	if a.action != "businessSave" {
		decision := "rejected"
		if a.action == "businessApprove" {
			decision = "approved"
		}
		id := admText(a.body["request_id"])
		if err := admAffected(a.db, `UPDATE ixl_business_reviews SET status=?,decided_by=?,decided_at=UTC_TIMESTAMP(6)
            WHERE scope_id=? AND request_id=? AND status='pending'`, decision, a.user, a.scope, id); err != nil {
			return err
		}
		return admAffected(a.db, `UPDATE ixl_inbox SET next_attempt_at=UTC_TIMESTAMP(6)
            WHERE scope_id=? AND request_id=? AND status='pending' AND next_attempt_at IS NULL`, a.scope, id)
	}
	key, op, mode := admText(a.body["object_key"]), admText(a.body["operation"]), admText(a.body["mode"])
	admCheck(apiKey.MatchString(key) && slices.Contains(admWrites, op), "business-route")
	row, err := one(a.db, "SELECT definition FROM ixl_objects WHERE object_key=? AND definition IS NOT NULL FOR SHARE", key)
	if err != nil {
		return err
	}
	def := obj(decode(row["definition"]))
	admCheck(yes(def["writesConfirmed"]) && apiOps(def, op) != nil, "operation-denied")
	const where = " WHERE scope_id=? AND object_key=? AND operation=?"
	old, err := one(a.db, "SELECT route_id,mode,target,token FROM ixl_business_routes"+where+" FOR UPDATE", a.scope, key, op)
	if err != nil {
		return err
	}
	if old["route_id"] != a.body["route_id"] {
		return fault(409, "conflict")
	}
	var target, secret any
	text := admText(a.body["target"])
	switch mode {
	case "sql", "manual":
	case "procedure":
		parts := strings.Split(text, ".")
		admCheck(obj(a.Config["source"])["driver"] != "sqlite" && len(parts) <= 2, "business-procedure")
		for _, part := range parts {
			admCheck(apiName.MatchString(part), "business-procedure")
		}
		target = text
	case "plugin":
		if _, err := a.workerPlugin(text); err != nil {
			return err
		}
		target = text
	case "rest":
		u, err := url.Parse(text)
		admCheck(admSecret(text, 2048) && err == nil && u.RawQuery == "" && !u.ForceQuery && u.Port() != "0" &&
			!strings.HasPrefix(u.Path, "//"), "invalid-endpoint")
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		if _, err = workerIP(ctx, text, workerInternal); err != nil {
			return err
		}
		target = text
		if key := admText(a.body["token"]); key != "" {
			admCheck(len(key) <= 2048 && admMatches("[A-Za-z0-9._~+/=-]+", key), "invalid-token")
			secret = a.seal(key)
		} else {
			admCheck(old["mode"] == "rest" && old["target"] == target && old["token"] != nil, "invalid-token")
			secret = old["token"]
		}
	default:
		return fault(422, "business-route")
	}
	if old == nil {
		return admAffected(a.db, `INSERT INTO ixl_business_routes(scope_id,object_key,operation,mode,target,token,route_id)
            VALUES(?,?,?,?,?,?,?)`, a.scope, key, op, mode, target, secret, token())
	}
	if old["mode"] == mode && old["target"] == target && old["token"] == secret {
		return nil
	}
	busy, err := one(a.db, `SELECT 1 FROM ixl_business_reviews r JOIN ixl_inbox i USING(request_id,scope_id)
        WHERE r.route_id=? AND i.status IN ('pending','processing') LIMIT 1`, old["route_id"])
	if err != nil {
		return err
	}
	if busy != nil {
		return fault(409, "business-in-progress")
	}
	return admAffected(a.db, "UPDATE ixl_business_routes SET mode=?,target=?,token=?,route_id=?"+where,
		mode, target, secret, token(), a.scope, key, op)
}
