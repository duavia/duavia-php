package main

import (
	"database/sql"
	"time"
)

func (s *Server) adminInvite(origin string) (M, error) {
	code := token()
	secret := M{"token": code, "expires": time.Now().Unix() + 900}
	if err := s.save("enrollment", s.seal(jsonText(secret))); err != nil {
		return nil, err
	}
	return M{"configured": true, "enrollment": code, "adminOrigin": origin}, nil
}

func (s *Server) adminInitialize(cfg, body M) (M, error) {
	for name, value := range map[string]string{
		"admin.crt": str(body["certificate"]), "admin.key": str(body["privateKey"]), "mysql-ca.pem": str(cfg["mysqlCa"]),
	} {
		if value != "" {
			if err := s.save(name, value); err != nil {
				return nil, err
			}
		}
	}
	result, err := s.adminInvite(str(cfg["adminOrigin"]))
	if err != nil {
		return nil, err
	}
	if err = s.configure(cfg); err != nil {
		return nil, err
	}
	if err = s.remove("token"); err != nil {
		return nil, err
	}
	return result, nil
}

func (s *Server) adminEnrollment() (M, error) {
	result := M{}
	err := transaction(s.SQL, func(tx *sql.Tx) error {
		if _, err := one(tx, "SELECT scope_id FROM ixl_scopes WHERE scope_id='default' FOR UPDATE"); err != nil {
			return err
		}
		row, err := one(tx, "SELECT admin_id FROM ixl_admins LIMIT 1 FOR UPDATE")
		if err != nil || row != nil {
			return err
		}
		result, err = s.adminInvite(str(s.Config["adminOrigin"]))
		return err
	})
	return result, err
}

func (s *Server) adminStatus(ready bool) M {
	status := s.health()
	status["configured"] = ready
	if !ready {
		return status
	}
	status["database"] = s.Config["database"]
	queues := M{}
	for _, key := range []string{"inbox", "deliveries", "exports", "ddl_steps"} {
		counts, err := rows(s.SQL, "SELECT status,COUNT(*) AS total FROM ixl_"+key+" GROUP BY status")
		if err != nil {
			status["mysql"], status["running"] = false, false
			return status
		}
		queues[key] = counts
	}
	status["queues"] = queues
	point, err := rows(s.SQL, "SELECT binlog_file,binlog_pos,blocked FROM ixl_cdc_offsets WHERE slot=1")
	status["position"], status["mysql"] = point, err == nil
	if err != nil {
		status["running"] = false
	}
	return status
}

func (s *Server) adminControl(action string) error {
	if !yes(s.health()["exclusive"]) {
		return fault(409, "not-exclusive")
	}
	switch action {
	case "pause":
		if err := s.save("paused", "1"); err != nil {
			return err
		}
	case "resume":
		if s.exists("reconcile") || s.health()["cdc"] == "reconciliation_required" {
			return fault(409, "reconciliation-required")
		}
		if err := s.remove("paused"); err != nil {
			return err
		}
	case "reconcile":
		if !s.exists("paused") {
			return fault(409, "pause-required")
		}
		if _, err := s.workerPoint(false); err != nil {
			return err
		}
		if err := exec(s.SQL, "UPDATE ixl_cdc_offsets SET blocked=FALSE WHERE slot=1"); err != nil {
			return err
		}
		if err := s.remove("reconcile"); err != nil {
			return err
		}
		s.update(M{"cdc": "stopped"})
	}
	s.update(M{"paused": s.exists("paused")})
	s.workersChanged()
	s.publish("")
	return nil
}
