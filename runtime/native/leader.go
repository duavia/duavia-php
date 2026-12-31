package main

import (
	"context"
	"maps"
	"net"
	"path/filepath"
	"syscall"
	"time"
)

func (s *Server) update(patch M) { s.mu.Lock(); defer s.mu.Unlock(); maps.Copy(s.state, patch) }
func (s *Server) health() M {
	s.mu.Lock()
	state := maps.Clone(s.state)
	s.mu.Unlock()
	state["paused"] = s.exists("paused")
	state["running"] = yes(state["exclusive"]) && !yes(state["paused"]) && state["cdc"] != "reconciliation_required"
	state["configured"] = s.exists("config")
	state["at"] = time.Now().Unix()
	return state
}
func (s *Server) running() bool { return yes(s.health()["running"]) }
func (s *Server) publish(scope string) {
	name := "*"
	if scope != "" {
		name = digest(scope)
	}
	listeners, _ := filepath.Glob(filepath.Join(s.Home, "sse-"+name+"-*"))
	for _, p := range listeners {
		c, e := net.DialTimeout("unixgram", p, 100*time.Millisecond)
		if e == nil {
			c.SetWriteDeadline(time.Now().Add(25 * time.Millisecond))
			c.Write([]byte("1"))
			c.Close()
		}
	}
}
func (s *Server) leader() {
	for s.ctx.Err() == nil {
		s.coordinate()
		s.update(M{"exclusive": false, "mysql": false})
		s.workersChanged()
		s.save("health", jsonText(s.health()))
		select {
		case <-s.ctx.Done():
			return
		case <-time.After(3 * time.Second):
		}
	}
}
func (s *Server) coordinate() {
	conn, e := s.SQL.Conn(s.ctx)
	if e != nil {
		return
	}
	defer conn.Close()
	name := "duavia." + str(s.Config["database"])
	var owned int
	if conn.QueryRowContext(s.ctx, "SELECT GET_LOCK(?,0)", name).Scan(&owned) != nil || owned != 1 {
		return
	}
	defer conn.ExecContext(context.Background(), "SELECT RELEASE_LOCK(?)", name)
	var connectionID int64
	if mysql40() && conn.QueryRowContext(s.ctx,"SELECT CONNECTION_ID()").Scan(&connectionID)!=nil{return}
	defer s.update(M{"exclusive": false})
	if s.exists("reconcile") {
		s.update(M{"cdc": "reconciliation_required"})
	}
	s.update(M{"exclusive": true, "mysql": true})
	s.workersChanged()
	previous := ""
	for s.ctx.Err() == nil {
		ctx, cancel := context.WithTimeout(s.ctx, 5*time.Second)
		if mysql40() {
			e=conn.QueryRowContext(ctx,"SELECT CONNECTION_ID()=?",connectionID).Scan(&owned)
		} else {
			e = conn.QueryRowContext(ctx, "SELECT IS_USED_LOCK(?)=CONNECTION_ID()", name).Scan(&owned)
		}
		cancel()
		if e != nil || owned != 1 {
			return
		}
		var disk syscall.Statfs_t
		if syscall.Statfs(s.Home, &disk) == nil {
			level := "ok"
			if disk.Bfree*10 <= disk.Blocks {
				level = "critical"
			} else if disk.Bfree*5 <= disk.Blocks {
				level = "warning"
			}
			s.update(M{"disk": level})
		}
		h := s.health()
		if s.save("health", jsonText(h)) != nil {
			return
		}
		current := str(h["paused"]) + str(h["cdc"])
		if previous != current {
			s.publish("")
			previous = current
		}
		select {
		case <-s.ctx.Done():
			return
		case <-time.After(3 * time.Second):
		}
	}
}
