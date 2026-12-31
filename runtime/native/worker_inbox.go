package main

import (
	"context"
	"database/sql"
	"errors"
	"time"

	"github.com/go-sql-driver/mysql"
)

func (s *Server) workerReserve() (M, error) {
	var task M
	err := transaction(s.SQL, func(tx *sql.Tx) error {
		row, err := one(tx, `SELECT i.request_id,i.scope_id FROM ixl_inbox i JOIN ixl_objects o USING(object_key)
			WHERE o.status='active' AND i.operation<>'export' AND
			((i.status='pending' AND i.next_attempt_at<=UTC_TIMESTAMP(6))
			OR (i.status='processing' AND i.lease_until<=UTC_TIMESTAMP(6)))
			ORDER BY i.next_attempt_at,i.request_id LIMIT 1 FOR UPDATE SKIP LOCKED`)
		if err != nil || row == nil {
			return err
		}
		task = row
		task["lease_id"] = token()
		return workerOne(tx, `UPDATE ixl_inbox SET lease_id=?,lease_until=UTC_TIMESTAMP(6)+INTERVAL 90 SECOND,
			status='processing',attempt_no=attempt_no+1 WHERE request_id=?`, row["lease_id"], row["request_id"])
	})
	return task, err
}

func workerLocked(tx DB, task M) (M, error) {
	row, err := one(tx, `SELECT * FROM ixl_inbox WHERE request_id=? AND scope_id=? AND status='processing'
		AND lease_id=? AND lease_until>UTC_TIMESTAMP(6) FOR UPDATE`, task["request_id"], task["scope_id"], task["lease_id"])
	if err == nil && row == nil {
		return nil, fault(409, "lease-expired")
	}
	return row, err
}

func (s *Server) workerComplete(tx *workerTx, row, result M) error {
	tx.inbox=true
	request, scope, cid := str(row["request_id"]), str(row["scope_id"]), str(row["connection_id"])
	result["request_id"] = request
	err := workerOne(tx, "UPDATE ixl_inbox SET status=?,result=?,lease_until=NULL,lease_id=NULL WHERE request_id=?",
		result["status"], jsonText(result), request)
	if err != nil {
		return err
	}
	callback, err := one(s.SQL, `SELECT c.callback,i.object_key,i.correlation_id FROM ixl_connections c
		JOIN ixl_inbox i USING(scope_id,connection_id) WHERE c.scope_id=? AND c.connection_id=?
		AND i.request_id=? AND c.callback IS NOT NULL AND c.status='active'`, scope, cid, request)
	if err != nil || callback == nil {
		return err
	}
	result["correlation_id"] = callback["correlation_id"]
	return workerInsert(tx, scope, cid, str(callback["object_key"]), nil, nil, request, str(callback["callback"]), result)
}

func workerProblem(err error) (string, string) {
	var issue *Fault
	var mysqlIssue *mysql.MySQLError
	if errors.As(err, &issue) {
		switch {
		case issue.Status >= 500:
			return "retry", issue.Code
		case issue.Status == 409:
			return "conflict", issue.Code
		default:
			return "rejected", issue.Code
		}
	}
	if errors.As(err, &mysqlIssue) {
		switch mysqlIssue.Number {
		case 1062, 1451, 1452:
			return "conflict", "storage-error"
		case 1048, 1264, 1292, 1406, 1644:
			return "rejected", "storage-error"
		}
	}
	return "retry", "storage-error"
}

func (s *Server) workerDenied(pipe *workerPipe, task M, issue error) error {
	reason, code := workerProblem(issue)
	if err := pipe.send(M{"status": reason}); err != nil {
		return err
	}
	decision, err := pipe.read("finish")
	if err != nil {
		return err
	}
	return s.workerTransaction(s.SQL, func(tx *workerTx) error {
		row, err := workerLocked(tx, task)
		if err != nil {
			return err
		}
		if decision["status"] == "retry" && reason == "retry" {
			return workerOne(tx, `UPDATE ixl_inbox SET status='pending',lease_id=NULL,lease_until=NULL,
				next_attempt_at=TIMESTAMPADD(SECOND,?,UTC_TIMESTAMP(6)) WHERE request_id=?`,
				num(decision["delay"]), row["request_id"])
		}
		if decision["status"] != "conflict" && decision["status"] != "rejected" {
			return workerProtocol
		}
		return s.workerComplete(tx, row, M{"status": decision["status"], "problem": code})
	})
}

func (s *Server) workerTask(ctx context.Context, p *workerPipe, task M) error {
	var failed error
	err := s.workerTransaction(s.DML, func(tx *workerTx) error {
		row, err := workerLocked(tx, task)
		if err != nil {
			return err
		}
		if err = p.send(M{"task": true, "attempt": num(row["attempt_no"])}); err != nil {
			return err
		}
		if _, err = p.read("authorize"); err != nil {
			return err
		}
		key, scope, cid, op := str(row["object_key"]), str(row["scope_id"]), str(row["connection_id"]), str(row["operation"])
		data, expected := obj(decode(row["data"])), obj(decode(row["expected"]))
		failed = apiCheck(s.SQL, scope, cid, key, op, data, expected)
		if failed != nil {
			return failed
		}
		if err = p.send(M{"status": "ok"}); err != nil {
			return err
		}
		if _, err = p.read("write"); err != nil {
			return err
		}
		if !s.running() {
			return fault(503, "paused")
		}
		var external string
		external, failed = s.workerWrite(ctx, tx, row, data, expected)
		if failed != nil {
			return failed
		}
		status := "ok"
		if external == "" {
			status = "deferred"
		}
		if err = p.send(M{"status": status}); err != nil {
			return err
		}
		decision, err := p.read("finish")
		if err != nil {
			return err
		}
		if decision["status"] == "deferred" && external == "" {
			return nil
		}
		if decision["status"] != "applied" || external == "" {
			return workerProtocol
		}
		return s.workerComplete(tx, row, M{"status": "applied", "external_id": external})
	})
	if failed != nil {
		return s.workerDenied(p, task, failed)
	}
	return err
}
func (s *Server) workerInbox(ctx context.Context) error {
	child, cancel := context.WithTimeout(ctx, 10*time.Minute)
	defer cancel()
	p, err := s.workerStart(child, M{"mode": "inbox"})
	if err != nil {
		return err
	}
	defer p.kill()
	for range 50 {
		if _, err = p.read("reserve"); err != nil {
			return err
		}
		var task M
		if s.running() {
			task, err = s.workerReserve()
		}
		if err != nil {
			return err
		}
		if task == nil {
			if err = p.send(M{"task": false}); err != nil {
				return err
			}
			break
		}
		if err = s.workerTask(child, p, task); err != nil {
			return err
		}
		s.publish(str(task["scope_id"]))
		if err = p.send(M{"ok": true}); err != nil {
			return err
		}
	}
	return p.done()
}
