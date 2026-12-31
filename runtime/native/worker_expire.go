package main

import (
	"context"
	"database/sql"
	"strconv"
	"strings"
)

func workerBeyond(durable, point M) bool {
	file, prior := str(durable["binlog_file"]), str(point["file"])
	if file=="outbox" && prior=="outbox" {return true}
	if file == prior {
		return num(durable["binlog_pos"]) > num(point["pos"])
	}
	i, j := strings.LastIndex(file, "."), strings.LastIndex(prior, ".")
	if i < 1 || j != i || file[:i] != prior[:j] {
		return false
	}
	a, errA := strconv.ParseUint(file[i+1:], 10, 64)
	b, errB := strconv.ParseUint(prior[j+1:], 10, 64)
	return errA == nil && errB == nil && a > b
}

func workerRemove(db DB, delivery any) error {
	if err := exec(db, "DELETE FROM ixl_delivery_attempts WHERE delivery_id=?", delivery); err != nil {
		return err
	}
	return exec(db, "DELETE FROM ixl_deliveries WHERE delivery_id=?", delivery)
}

func workerPurge(tx DB, days int) error {
	durable, err := one(tx, "SELECT binlog_file,binlog_pos FROM ixl_cdc_offsets WHERE slot=1 AND blocked=FALSE")
	if err != nil || durable == nil {
		return err
	}
	captures, err := rows(tx, `SELECT o.event_id,o.cdc_position FROM ixl_outbox o
  LEFT JOIN ixl_deliveries d ON d.event_id=o.event_id
    AND (d.status NOT IN ('accepted','published','abandoned') OR d.updated_at>=DATE_SUB(UTC_TIMESTAMP(6),INTERVAL ? DAY))
  WHERE o.planned_at<DATE_SUB(UTC_TIMESTAMP(6),INTERVAL ? DAY) AND d.delivery_id IS NULL
  ORDER BY o.planned_at LIMIT 100 FOR UPDATE SKIP LOCKED`, days, days)
	if err != nil {
		return err
	}
	for _, row := range captures {
		if !workerBeyond(durable, obj(decode(row["cdc_position"]))) {
			continue
		}
		jobs, err := rows(tx, `SELECT delivery_id,status,updated_at<DATE_SUB(UTC_TIMESTAMP(6),INTERVAL ? DAY) AS expired
    FROM ixl_deliveries WHERE event_id=? FOR UPDATE`, days, row["event_id"])
		if err != nil {
			return err
		}
		settled := true
		for _, job := range jobs {
			status := str(job["status"])
			if !yes(job["expired"]) || status != "accepted" && status != "published" && status != "abandoned" {
				settled = false
				break
			}
		}
		if !settled {
			continue
		}
		for _, job := range jobs {
			if err = workerRemove(tx, job["delivery_id"]); err != nil {
				return err
			}
		}
		if err = exec(tx, "DELETE FROM ixl_outbox WHERE event_id=?", row["event_id"]); err != nil {
			return err
		}
	}
	return nil
}

func (s *Server) workerExpire(ctx context.Context) error {
	settings, err := workerSetting(s.SQL)
	if err != nil {
		return err
	}
	replay := num(settings["replay_days"])
	dedup := max(90, replay, num(settings["dedup_days"]))
	for _, q := range []string{
		"DELETE FROM ixl_webhook_nonces WHERE expires_at<UTC_TIMESTAMP(6) LIMIT 500",
		"DELETE FROM ixl_ip_limits WHERE minute_id < UNIX_TIMESTAMP() DIV 60 - 1 LIMIT 5000",
		"DELETE FROM ixl_sessions WHERE expires_at<UTC_TIMESTAMP(6) LIMIT 500",
	} {
		if err = exec(s.SQL, q); err != nil {
			return err
		}
	}
	err = exec(s.SQL, "DELETE FROM ixl_audit WHERE created_at<DATE_SUB(UTC_TIMESTAMP(6),INTERVAL ? DAY) LIMIT 500", settings["audit_days"])
	if err != nil || !s.running() || s.health()["cdc"] != "running" {
		return err
	}
	if err = transaction(s.SQL, func(tx *sql.Tx) error { return workerPurge(tx, replay) }); err != nil {
		return err
	}
	err = transaction(s.SQL, func(tx *sql.Tx) error {
		jobs, err := rows(tx, `SELECT delivery_id FROM ixl_deliveries WHERE request_id IS NOT NULL AND status IN ('accepted','abandoned')
   AND updated_at<DATE_SUB(UTC_TIMESTAMP(6),INTERVAL ? DAY) LIMIT 200 FOR UPDATE SKIP LOCKED`, replay)
		if err != nil {
			return err
		}
		for _, job := range jobs {
			if err = workerRemove(tx, job["delivery_id"]); err != nil {
				return err
			}
		}
		return nil
	})
	if err != nil {
		return err
	}
	if mysql40(){return s.expireLegacy(ctx,replay,dedup)}
	for _, item := range []struct {
		q    string
		days int
	}{
		{`DELETE FROM ixl_export_items WHERE created_at<DATE_SUB(UTC_TIMESTAMP(6),INTERVAL ? DAY)
    AND EXISTS (SELECT 1 FROM ixl_exports x WHERE x.batch_id=ixl_export_items.batch_id AND x.status='completed')
    AND NOT EXISTS (SELECT 1 FROM ixl_outbox o WHERE o.batch_id=ixl_export_items.batch_id) LIMIT 500`, replay},
		{`DELETE FROM ixl_exports WHERE created_at<DATE_SUB(UTC_TIMESTAMP(6),INTERVAL ? DAY) AND status='completed'
    AND NOT EXISTS (SELECT 1 FROM ixl_export_items i WHERE i.batch_id=ixl_exports.batch_id)
    AND NOT EXISTS (SELECT 1 FROM ixl_outbox o WHERE o.batch_id=ixl_exports.batch_id) LIMIT 500`, dedup},
		{`DELETE FROM ixl_inbox WHERE updated_at<DATE_SUB(UTC_TIMESTAMP(6),INTERVAL ? DAY)
    AND status IN ('applied','conflict','rejected')
    AND NOT EXISTS (SELECT 1 FROM ixl_deliveries d WHERE d.request_id=ixl_inbox.request_id)
    AND NOT EXISTS (SELECT 1 FROM ixl_exports x WHERE x.request_id=ixl_inbox.request_id) LIMIT 500`, dedup},
		{`DELETE FROM ixl_causality WHERE applied_at<DATE_SUB(UTC_TIMESTAMP(6),INTERVAL ? DAY)
    AND NOT EXISTS (SELECT 1 FROM ixl_outbox o WHERE o.scope_id=ixl_causality.scope_id AND o.root_event_id=ixl_causality.root_event_id)
    AND NOT EXISTS (SELECT 1 FROM ixl_inbox i WHERE i.request_id=ixl_causality.request_id) LIMIT 500`, dedup},
	} {
		if ctx.Err() != nil {
			return ctx.Err()
		}
		if err = exec(s.SQL, item.q, item.days); err != nil {
			return err
		}
	}
	return nil
}
