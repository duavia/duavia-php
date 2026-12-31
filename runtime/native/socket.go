package main

import (
	"bufio"
	"errors"
	"github.com/go-sql-driver/mysql"
	"io"
	"log"
	"net"
	"os"
	"path/filepath"
	"time"
)

func (s *Server) dispatch(command string, args []any) (any, error) {
	if command == "install" || command == "maintenance" {
		s.setupLock.Lock()
		defer s.setupLock.Unlock()
		if len(args) == 1 {
			args = append(args, M{})
		}
		return s.setup(command, str(args[0]), obj(args[1]))
	}
	if !yes(s.health()["exclusive"]) {
		return nil, fault(503, "not-exclusive")
	}
	if command == "manage" {
		actor, action, body := obj(args[0]), str(args[1]), obj(args[2])
		switch action {
		case "refreshSchema", "plan", "apply", "objectState", "partnerPlan", "partnerApply", "integrationPlan", "integrationApply", "aiSettings", "aiSuggest", "impactOptions", "impactRun", "simulationOptions", "simulationRun":
			return s.designer(actor, action, body)
		default:
			return s.admin(actor, action, body)
		}
	}
	if command != "validateProfile" && !s.running() {
		return nil, fault(503, "unavailable")
	}
	return s.api(command, args)
}
func replyError(err error) []any {
	var f *Fault
	if errors.As(err, &f) {
		return []any{f.Status, f.Code}
	}
	var sqlErr *mysql.MySQLError
	if errors.As(err, &sqlErr) {
		switch sqlErr.Number {
		case 1062, 1451, 1452:
			return []any{409, "constraint"}
		}
		log.Printf("mysql %d", sqlErr.Number)
	} else {
		log.Printf("job %T", err)
	}
	return []any{503, "unavailable"}
}
func (s *Server) handle(c net.Conn) {
	defer c.Close()
	defer func() {
		if v := recover(); v != nil {
			reply := []any{422, "invalid"}
			if f, ok := v.(*Fault); ok {
				reply = replyError(f)
			}
			io.WriteString(c, jsonText(reply))
		}
	}()
	c.SetDeadline(time.Now().Add(285 * time.Second))
	raw, e := bufio.NewReader(io.LimitReader(c, 16<<20)).ReadBytes('\n')
	if e != nil {
		fail(413, "limit")
	}
	request := arr(decode(raw))
	if len(request) != 2 {
		fail(422, "invalid")
	}
	result, e := s.dispatch(str(request[0]), arr(request[1]))
	reply := []any{200, result}
	if e != nil {
		reply = replyError(e)
	}
	io.WriteString(c, jsonText(reply))
}
func (s *Server) listen() (net.Listener, error) {
	socket := filepath.Join(s.Home, "jobs.sock")
	if c, e := net.Dial("unix", socket); e == nil {
		c.Close()
		return nil, fault(409, "already-running")
	}
	if e := os.Remove(socket); e != nil && !os.IsNotExist(e) {
		return nil, e
	}
	return net.Listen("unix", socket)
}
func (s *Server) serve(listener net.Listener) error {
	limit := make(chan struct{}, 32)
	for {
		c, e := listener.Accept()
		if e != nil {
			return e
		}
		limit <- struct{}{}
		go func() { defer func() { <-limit }(); s.handle(c) }()
	}
}
