package main

import (
	"context"
	"database/sql"
	"errors"
	"github.com/alexbrainman/odbc"
	"github.com/go-sql-driver/mysql"
	"os"
	"slices"
	"sync"
	"time"
)

type admPinned struct{ conn *sql.Conn }

func (p admPinned) Query(q string, args ...any) (*sql.Rows, error) {
	return p.conn.QueryContext(context.Background(), q, args...)
}
func (p admPinned) Exec(q string, args ...any) (sql.Result, error) {
	return p.conn.ExecContext(context.Background(), q, args...)
}
func (p admPinned) QueryRow(q string, args ...any) *sql.Row {
	return p.conn.QueryRowContext(context.Background(), q, args...)
}

var admInstallMutex sync.Mutex
var admPreview struct {
	body    M
	check   string
	expires time.Time
	timer   *time.Timer
}

func admRemember(body, plan M) {
	if admPreview.timer != nil {
		admPreview.timer.Stop()
	}
	admPreview.body = body
	admPreview.check = jsonText([]M{body, plan})
	admPreview.expires = time.Now().Add(15 * time.Minute)
	admPreview.timer = time.AfterFunc(15*time.Minute, func() {
		admInstallMutex.Lock()
		defer admInstallMutex.Unlock()
		if !time.Now().Before(admPreview.expires) {
			admPreview.body = nil
			admPreview.check = ""
		}
	})
}

func (s *Server) setup(command, action string, body M) (any, error) {
	admInstallMutex.Lock()
	defer admInstallMutex.Unlock()
	ready := s.exists("config")
	livePlan := admPreview.body != nil && time.Now().Before(admPreview.expires)
	if command == "install" {
		if ready || !s.exists("token") || !slices.Contains([]string{"doctor", "plan", "apply"}, action) {
			return nil, fault(404, "not-found")
		}
	} else {
		switch action {
		case "status":
			return s.adminStatus(ready), nil
		case "doctor":
			if ready || !livePlan {
				return s.adminStatus(ready), nil
			}
		case "enrollment":
			if !ready || !yes(s.health()["exclusive"]) {
				return nil, fault(409, "not-exclusive")
			}
			return s.adminEnrollment()
		case "pause", "resume":
			if err := s.adminControl(action); err != nil {
				return nil, err
			}
			return s.adminStatus(ready), nil
		case "plan", "apply", "uninstall":
		default:
			return nil, fault(404, "not-found")
		}
		if !ready {
			if !livePlan || action == "uninstall" {
				return nil, fault(409, "setup-required")
			}
			body = admPreview.body
		}
	}
	value, err := s.adminMigrate(action, body, ready)
	return value, setupFailure(err, "database-unavailable")
}

func setupLoginError(code string) error {
	if code == "database-unavailable" {
		return fault(422, "invalid-credentials")
	}
	return fault(422, "source-credentials")
}

func setupFailure(err error, code string) error {
	var known *Fault
	if err == nil || errors.As(err, &known) {
		return err
	}
	var sqlErr *mysql.MySQLError
	if errors.As(err, &sqlErr) {
		switch sqlErr.Number {
		case 1062, 1451, 1452:
			return fault(409, "constraint")
		case 1205, 1213:
			return fault(409, "conflict")
		case 1045:
			return setupLoginError(code)
		}
	}
	var odbcErr *odbc.Error
	if errors.As(err, &odbcErr) {
		for _, record := range odbcErr.Diag {
			if record.State == "28000" || record.NativeError == 1045 {
				return setupLoginError(code)
			}
			if record.State == "IM002" || record.State == "IM003" {
				if code == "database-unavailable" {
					return fault(503, "mysql-dsn")
				}
				return fault(503, "source-odbc")
			}
		}
	}
	var path *os.PathError
	if errors.As(err, &path) {
		switch path.Op {
		case "open", "read":
			code = "file-read"
		case "remove", "unlink":
			code = "file-remove"
		default:
			code = "file-write"
		}
	}
	return fault(503, code)
}
