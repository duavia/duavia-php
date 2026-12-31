package main

import (
	"strings"
	"unicode/utf8"
)

func admDefaults() M {
	return M{"max_attempts": 8, "connect_seconds": 5, "timeout_seconds": 30, "lease_seconds": 90,
		"retry_seconds": 5, "retry_cap_seconds": 900, "parallel_deliveries": 8, "replay_days": 30,
		"dedup_days": 90, "audit_days": 365, "backlog_high": 10000, "backlog_low": 5000, "api_requests_per_ip": 0}
}

func admSettings(db DB) (M, error) {
	entries, err := rows(db, "SELECT setting_key,setting_value FROM ixl_settings")
	if err != nil {
		return nil, err
	}
	result := admDefaults()
	for _, entry := range entries {
		key := str(entry["setting_key"])
		if _, ok := result[key]; ok {
			result[key] = num(entry["setting_value"])
		}
	}
	return result, nil
}

func (a admRequest) saveSettings() error {
	keys := admDefaults()
	for key := range keys {
		low := 1
		if key == "api_requests_per_ip" {
			low = 0
		}
		admCheck(admNumber(a.body[key], low, 2147483647), "invalid")
	}
	value := func(k string) int { return num(a.body[k]) }
	admCheck(value("backlog_high") > value("backlog_low") && value("dedup_days") >= max(90, value("replay_days")) &&
		value("lease_seconds") >= 60+value("timeout_seconds") && value("timeout_seconds") <= 60 &&
		value("parallel_deliveries") <= 32 && value("retry_seconds") <= value("retry_cap_seconds"), "invalid")
	for key := range keys {
		err := exec(a.db, `INSERT INTO ixl_settings(setting_key,setting_value) VALUES(?,?) AS fresh
            ON DUPLICATE KEY UPDATE setting_value=fresh.setting_value`, key, value(key))
		if err != nil {
			return err
		}
	}
	return nil
}

func (a admRequest) preferences() (M, error) {
	if a.action == "prefer" {
		key, settings := admText(a.body["view"]), obj(a.body["settings"])
		admCheck(admMatches("[a-zA-Z]{1,64}", key) && settings != nil && len(jsonText(settings)) <= 32000, "preferences")
		return M{}, exec(a.db, `INSERT INTO ixl_preferences(scope_id,admin_id,view_key,settings) VALUES(?,?,?,?) AS fresh
            ON DUPLICATE KEY UPDATE settings=fresh.settings`, a.scope, a.user, key, jsonText(settings))
	}
	entries, err := rows(a.db, "SELECT view_key,settings FROM ixl_preferences WHERE scope_id=? AND admin_id=?", a.scope, a.user)
	if err != nil {
		return nil, err
	}
	result := M{}
	for _, row := range entries {
		result[str(row["view_key"])] = decode(row["settings"])
	}
	return result, nil
}

func (a admRequest) operate() error {
	switch a.action {
	case "revoke":
		return admAffected(a.db, `UPDATE ixl_credentials SET revoked_at=UTC_TIMESTAMP(6),status='revoked'
            WHERE scope_id=? AND credential_id=? AND status='active'`, a.scope, a.body["credential_id"])
	case "connectionState":
		status := "suspended"
		if a.body["active"] == true {
			status = "active"
		}
		return admAffected(a.db, "UPDATE ixl_connections SET status=? WHERE scope_id=? AND connection_id=?", status, a.scope, a.body["connection_id"])
	case "abandon":
		reason := admText(a.body["reason"])
		admCheck(strings.TrimSpace(reason) != "" && utf8.RuneCountInString(reason) <= 200, "reason")
		return admAffected(a.db, `UPDATE ixl_deliveries SET status='abandoned',error_code=? WHERE scope_id=? AND delivery_id=?
            AND status IN ('failed','blocked','retry')`, reason, a.scope, a.body["delivery_id"])
	}
	settings, err := admSettings(a.db)
	if err != nil {
		return err
	}
	return admAffected(a.db, `UPDATE ixl_deliveries SET status='retry',next_attempt_at=UTC_TIMESTAMP(6),error_code=NULL
        WHERE scope_id=? AND delivery_id=? AND status IN ('failed','blocked','accepted','abandoned','published')
        AND created_at>=TIMESTAMPADD(DAY,?,UTC_TIMESTAMP(6))`, a.scope, a.body["delivery_id"], -num(settings["replay_days"]))
}
