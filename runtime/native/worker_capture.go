package main

import (
	"context"
	"database/sql"
	"time"
)

func (s *Server) workerPoint(init bool) (M, error) {
	point, err := one(s.SQL, "SELECT * FROM ixl_cdc_offsets WHERE slot=1")
	if err != nil {
		return nil, err
	}
	if yes(s.Config["legacyMysql"]) {
		return s.outboxPoint(point,init)
	}
	cdc, err := s.connect(s.Config, obj(s.Config["cdc"]))
	if err != nil {
		return nil, err
	}
	defer cdc.Close()
	var id string
	if err = cdc.QueryRow("SELECT @@server_uuid").Scan(&id); err != nil {
		return nil, err
	}
	if point == nil {
		if !init {
			return nil, fault(409, "reconciliation-required")
		}
		cursor, err := one(cdc, binaryLogStatus(s.Config))
		if err != nil {
			return nil, err
		}
		if cursor == nil {
			return nil, fault(409, "binlog-disabled")
		}
		orphan, err := one(s.SQL, "SELECT event_id FROM ixl_outbox LIMIT 1")
		if err != nil {
			return nil, err
		}
		if orphan != nil {
			return nil, fault(409, "unreconciled-outbox")
		}
		err = exec(s.SQL, "INSERT INTO ixl_cdc_offsets(slot,source_uuid,binlog_file,binlog_pos) VALUES(1,?,?,?)",
			id, cursor["File"], cursor["Position"])
		if err != nil {
			return nil, err
		}
		return one(s.SQL, "SELECT * FROM ixl_cdc_offsets WHERE slot=1")
	}
	if str(point["source_uuid"]) != id {
		return nil, fault(409, "source-changed")
	}
	logs, err := rows(cdc, "SHOW BINARY LOGS")
	if err != nil {
		return nil, err
	}
	for _, log := range logs {
		if str(log["Log_name"]) == str(point["binlog_file"]) && num(log["File_size"]) >= num(point["binlog_pos"]) {
			return point, nil
		}
	}
	return nil, fault(409, "binlog-missing")
}

func (s *Server) workerCapture(ctx context.Context) (err error) {
	if yes(s.Config["legacyMysql"]) {
		return s.captureOutbox(ctx)
	}
	run, cancel := context.WithCancel(ctx)
	defer cancel()
	defer func() {
		if ctx.Err() != nil || !s.running() {
			s.update(M{"cdc": "stopped"})
			return
		}
		if err != nil {
			s.update(M{"cdc": "reconciliation_required"})
			_ = s.save("reconcile", "1")
			_ = exec(s.SQL, "UPDATE ixl_cdc_offsets SET blocked=TRUE WHERE slot=1")
			s.publish("")
		}
	}()
	point, err := s.workerPoint(true)
	if err != nil {
		return err
	}
	if yes(point["blocked"]) {
		return fault(409, "reconciliation-required")
	}
	cfg := s.Config
	credentials := obj(cfg["cdc"])
	request := M{"mode": "capture", "database": cfg["database"], "user": credentials["user"],
		"password": credentials["password"], "serverId": cfg["serverId"], "file": point["binlog_file"], "pos": num(point["binlog_pos"])}
	if socket := str(cfg["mysqlSocket"]); socket != "" {
		request["mysqlSocket"] = socket
	} else {
		request["host"], request["port"], request["ca"] = cfg["host"], cfg["port"], str(cfg["mysqlCa"])
	}
	channel, err := s.workerStart(run, request)
	if err != nil {
		return err
	}
	defer channel.kill()
	go func() {
		ticker := time.NewTicker(time.Second)
		defer ticker.Stop()
		for {
			select {
			case <-run.Done():
				return
			case <-ticker.C:
				if !s.running() {
					cancel()
					return
				}
			}
		}
	}()
	s.update(M{"cdc": "running", "cdc_lag_ms": 0})
	for run.Err() == nil && s.running() {
		command, err := channel.read("event", "checkpoint")
		if err != nil {
			return err
		}
		if !s.running() {
			return nil
		}
		reply := M{"ok": true}
		if command["type"] == "event" {
			scope, err := s.workerPlan(channel, command)
			if err != nil {
				return err
			}
			if scope == "" {
				reply = M{"skip": true}
			} else {
				s.publish(scope)
			}
		} else {
			err := transaction(s.SQL, func(tx *sql.Tx) error {
				file, pos := str(command["file"]), num(command["pos"])
				if file == "" || pos < 4 {
					return workerProtocol
				}
				if ddl := str(command["ddl"]); ddl != "" {
					if err := exec(tx, "INSERT INTO ixl_cdc_history(binlog_file,binlog_pos,ddl) VALUES(?,?,?)",
						file, pos, ddl); err != nil {
						return err
					}
				}
				return workerOne(tx, "UPDATE ixl_cdc_offsets SET binlog_file=?,binlog_pos=? WHERE slot=1 AND blocked=FALSE", file, pos)
			})
			if err != nil {
				return err
			}
			lag := time.Now().UnixMilli() - int64(num(command["timestamp"]))*1000
			s.update(M{"cdc": "running", "cdc_lag_ms": max(int64(0), lag)})
		}
		if err := channel.send(reply); err != nil {
			return err
		}
	}
	return nil
}

func workerOne(db DB, query string, args ...any) error {
	result, err := db.Exec(query, args...)
	if err != nil {
		return err
	}
	count, err := result.RowsAffected()
	if err != nil {
		return err
	}
	if count != 1 {
		return fault(409, "lease-expired")
	}
	return nil
}
