package main

import (
	"context"
	"database/sql"
)

type workerOutcome struct {
	state  string
	status int
	code   string
	after  int
}

func workerSetting(db DB) (M, error) {
	list, err := rows(db, "SELECT setting_key,setting_value FROM ixl_settings")
	if err != nil {
		return nil, err
	}
	out := M{"max_attempts": 8, "connect_seconds": 5, "timeout_seconds": 30, "retry_seconds": 5, "retry_cap_seconds": 900,
		"lease_seconds": 90, "parallel_deliveries": 8, "replay_days": 30, "dedup_days": 90, "audit_days": 365,
		"backlog_high": 10000, "backlog_low": 5000}
	for _, row := range list {
		out[str(row["setting_key"])] = max(1, num(row["setting_value"]))
	}
	out["lease_seconds"] = max(num(out["lease_seconds"]), num(out["timeout_seconds"])+60)
	return out, nil
}

func (s *Server) workerLease(route, settings, message M) (M, error) {
	var job M
	args := []any{route["scope_id"], route["connection_id"]}
	condition := `((d.status IN ('pending','retry','queued') AND d.next_attempt_at<=UTC_TIMESTAMP(6))
		OR (d.status='processing' AND d.lease_until<UTC_TIMESTAMP(6)))`
	if message != nil {
		condition = "d.status='queued' AND d.delivery_id=?"
		args = append(args, message["delivery_id"])
	}
	err := transaction(s.SQL, func(tx *sql.Tx) error {
		row, err := one(tx, `SELECT d.* FROM ixl_deliveries d JOIN ixl_objects o ON o.object_key=d.object_key
			LEFT JOIN ixl_deliveries p ON p.scope_id=d.scope_id AND p.destination_id=d.destination_id
				AND p.object_key=d.object_key AND p.local_key=d.local_key AND p.cdc_order<d.cdc_order
				AND p.status NOT IN ('accepted','published','abandoned')
			WHERE o.status='active' AND d.scope_id=? AND d.destination_id=? AND `+condition+`
			AND p.delivery_id IS NULL
			ORDER BY d.cdc_order LIMIT 1 FOR UPDATE OF d SKIP LOCKED`, args...)
		if err != nil || row == nil {
			return err
		}
		if message != nil && jsonText(message) != jsonText(workerPublic(obj(decode(row["body"])))) {
			return fault(409, "divergent-delivery")
		}
		if row["status"] == "processing" {
			err = exec(tx, `UPDATE ixl_delivery_attempts SET finished_at=UTC_TIMESTAMP(6),status='expired',error_code='lease-expired'
				WHERE delivery_id=? AND attempt_no=?`, row["delivery_id"], row["attempt_no"])
			if err != nil {
				return err
			}
		}
		row["lease_id"], row["attempt_no"] = uuid(), num(row["attempt_no"])+1
		err = workerOne(tx, `UPDATE ixl_deliveries SET lease_id=?,lease_until=TIMESTAMPADD(SECOND,?,UTC_TIMESTAMP(6)),
			attempt_no=?,status='processing',error_code=NULL WHERE delivery_id=?`,
			row["lease_id"], settings["lease_seconds"], row["attempt_no"], row["delivery_id"])
		if err != nil {
			return err
		}
		job = row
		return exec(tx, `INSERT INTO ixl_delivery_attempts(delivery_id,attempt_no,started_at,status)
			VALUES(?,?,UTC_TIMESTAMP(6),'processing')`, job["delivery_id"], job["attempt_no"])
	})
	return job, err
}

func (s *Server) workerFinish(ctx context.Context, p *workerPipe, job, settings M, result workerOutcome) error {
	failures := 0
	if result.state == "retry" {
		err := s.SQL.QueryRow("SELECT COUNT(*) FROM ixl_delivery_attempts WHERE delivery_id=? AND status IN ('expired','retry')",
			job["delivery_id"]).Scan(&failures)
		if err != nil {
			return err
		}
	}
	limit := num(settings["max_attempts"])
	if result.code == "network-offline" {limit = max(limit, failures+2)}
	reply, err := s.workerCommand(ctx, p, M{"action": "finish", "state": result.state, "after": result.after,
		"failures": failures, "max_attempts": limit, "retry_seconds": settings["retry_seconds"],
		"retry_cap_seconds": settings["retry_cap_seconds"], "lease_seconds": settings["lease_seconds"]})
	if err != nil {
		return err
	}
	if p != nil {
		if err = p.done(); err != nil {
			return err
		}
	}
	state := str(reply["state"])
	if state != result.state && !(state == "failed" && result.state == "retry") || num(reply["delay"]) < 0 {
		return workerProtocol
	}
	var code, status any
	if result.code != "" {
		code = result.code
	}
	if result.status > 0 {
		status = result.status
	}
	err = transaction(s.SQL, func(tx *sql.Tx) error {
		err := workerOne(tx, `UPDATE ixl_deliveries SET status=?,error_code=?,lease_id=NULL,lease_until=NULL,
			next_attempt_at=TIMESTAMPADD(SECOND,?,UTC_TIMESTAMP(6)) WHERE delivery_id=? AND scope_id=?
			AND destination_id=? AND status='processing' AND lease_id=? AND lease_until>UTC_TIMESTAMP(6)`,
			state, code, num(reply["delay"]), job["delivery_id"], job["scope_id"], job["destination_id"], job["lease_id"])
		if err != nil {
			return err
		}
		return workerOne(tx, `UPDATE ixl_delivery_attempts SET finished_at=UTC_TIMESTAMP(6),status=?,http_status=?,error_code=?
			WHERE delivery_id=? AND attempt_no=?`, state, status, code, job["delivery_id"], job["attempt_no"])
	})
	if err == nil {
		s.publish(str(job["scope_id"]))
	}
	return err
}

func (s *Server) workerSend(ctx context.Context, job, settings M, queued bool) error {
	target, mapping, err := s.workerPermit(job)
	if err != nil {
		return s.workerFinish(ctx, nil, job, settings, workerFailure(err))
	}
	if target == nil {
		return s.workerFinish(ctx, nil, job, settings, workerOutcome{"blocked", 0, "unauthorized", 0})
	}
	if target["channel"] == "network" {
		result := s.networkSend(ctx, job, queued || mapping != nil || target["callback"] != nil)
		return s.workerFinish(ctx, nil, job, settings, result)
	}
	pipe, err := s.workerStart(ctx, M{"mode": "dispatch", "channel": target["channel"], "from_queue": queued,
		"event": job["event_id"] != nil, "topic": str(target["topic_arn"]) != "", "queue": str(target["queue_url"]) != ""})
	if err != nil {
		return err
	}
	defer pipe.kill()
	route, err := pipe.read()
	if err != nil {
		return err
	}
	var result workerOutcome
	switch route["transport"] {
	case "cloudflare":
		result = s.workerCloudPublish(ctx, pipe, target, job)
	case "aws":
		result = s.workerAWSPublish(ctx, pipe, target, job)
	case "https":
		result = s.workerWebhook(ctx, pipe, target, job, settings, mapping)
	default:
		return workerProtocol
	}
	return s.workerFinish(ctx, pipe, job, settings, result)
}
