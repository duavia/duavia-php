package main

import (
	"bufio"
	"context"
	"database/sql"
	"encoding/json"
	"io"
	"net"
	"path/filepath"
	"time"
)

const networkMarker = "duavia://network"

func networkOp(op string) bool { return op == "create" || op == "update" || op == "delete" }

func (a admRequest) networkRoute(id string, update bool) error {
	for _, key := range []string{"destination", "callback", "aws", "cloudflare", "topic_arn", "queue_url", "inbound_queue_url", "sns_dlq", "sqs_dlq"} {
		value := a.body[key]
		admCheck(value == nil || value == "" || key == "destination" && value == networkMarker, "invalid-endpoint")
	}
	admCheck(len(arr(a.body["allowed_ips"])) == 0, "invalid-allowed-ips")
	if update {
		restricted, err := one(a.db, "SELECT 1 FROM ixl_connection_networks WHERE scope_id=? AND connection_id=? LIMIT 1 FOR UPDATE", a.scope, id)
		if err != nil {return err}
		admCheck(restricted == nil, "invalid-allowed-ips")
	}
	return nil
}

func networkConnection(db DB, scope, conn string) (M,error) {
	route, err := one(db, `SELECT c.connection_key FROM ixl_connections c JOIN ixl_scopes s USING(scope_id)
		WHERE c.scope_id=? AND c.connection_id=? AND c.status='active' AND s.status='active'
		AND c.channel='network' AND c.destination=? AND c.callback IS NULL FOR SHARE`, scope, conn, networkMarker)
	if err != nil {return nil, err}
	if route == nil {return nil, fault(403,"denied")}
	restricted, err := one(db, "SELECT 1 FROM ixl_connection_networks WHERE scope_id=? AND connection_id=? LIMIT 1 FOR SHARE",scope,conn)
	if err != nil {return nil, err}
	if restricted != nil {return nil, fault(403,"denied")}
	return route,nil
}

func (s *Server) networkJob(command, scope, conn string, args []any) (any,error) {
	if command == "networkEvent" {
		if _, err := networkConnection(s.SQL, scope, conn); err != nil {return nil,err}
		return s.apiEvent(scope,conn,str(args[2]),obj(args[3]),true)
	}
	var result M
	err := transaction(s.SQL, func(tx *sql.Tx) error {
		route, err := networkConnection(tx,scope,conn)
		if err != nil {return err}
		if command == "networkContract" {
			result, err = networkContract(tx,scope,conn,route)
			return err
		}
		result = M{}
		return exec(tx,`UPDATE ixl_deliveries SET next_attempt_at=UTC_TIMESTAMP(6)
			WHERE scope_id=? AND destination_id=? AND status='retry' AND error_code='network-offline'`,scope,conn)
	})
	if err == nil && command == "networkWake" {
		s.wake.schedule([2]string{scope,conn})
	}
	return result,err
}

func (s *Server) networkSend(ctx context.Context, job M, invalid bool) workerOutcome {
	offline := workerOutcome{"retry",0,"network-offline",0}
	blocked := workerOutcome{"blocked",0,"network-denied",0}
	event := obj(decode(job["body"]))
	if invalid || job["request_id"] != nil || job["event_id"] == nil || job["event_id"] != event["event_id"] ||
		job["delivery_id"] != event["delivery_id"] || job["object_key"] != event["object_key"] ||
		!networkOp(str(event["operation"])) || event["batch_id"] != nil {
		return blocked
	}
	ctx,cancel := context.WithTimeout(ctx,35*time.Second)
	defer cancel()
	socket, err := (&net.Dialer{}).DialContext(ctx, "unix", filepath.Join(s.Home,"network.sock"))
	if err != nil {return offline}
	defer socket.Close()
	deadline,_ := ctx.Deadline()
	if socket.SetDeadline(deadline) != nil {return offline}
	args := []any{job["scope_id"],job["destination_id"],job["delivery_id"],workerPublic(event)}
	if json.NewEncoder(socket).Encode([]any{"deliver",args}) != nil {return offline}
	line, err := bufio.NewReader(io.LimitReader(socket,65536)).ReadBytes('\n')
	if err != nil || !json.Valid(line) {return offline}
	reply := arr(decode(line))
	if len(reply) != 2 {return offline}
	switch reply[0] {
	case json.Number("202"):
		receipt := obj(reply[1])
		if apiID(receipt["request_id"],96) && apiID(receipt["status"],64) {
			return workerOutcome{"accepted",0,"",0}
		}
	case json.Number("403"),json.Number("422"):
		return blocked
	}
	return offline
}
