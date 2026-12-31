package main

import "context"

func (s *Server) workerQueued(ctx context.Context, route, settings M, kind string, body M) error {
	if !s.running() || body == nil {
		return fault(409, "queue-payload")
	}
	q := route[kind]
	owners, err := rows(s.SQL, `SELECT * FROM ixl_connections WHERE queue_url=? OR inbound_queue_url=?`, q, q)
	if err != nil {
		return err
	}
	if len(owners) != 1 {
		return fault(409, "queue-owner")
	}
	current := owners[0]
	if current["status"] != "active" || current["channel"] != route["channel"] || current[kind] != q ||
		current["scope_id"] != route["scope_id"] || current["connection_id"] != route["connection_id"] ||
		kind == "queue_url" && current["destination"] != route["destination"] {
		return fault(409, "queue-owner")
	}
	if kind == "inbound_queue_url" {
		_, err = s.apiEvent(str(route["scope_id"]), str(route["connection_id"]), str(body["event_id"]), body)
		return err
	}
	job, err := s.workerLease(route, settings, body)
	if err != nil {
		return err
	}
	if job != nil {
		return s.workerSend(ctx, job, settings, true)
	}
	stored, err := one(s.SQL, `SELECT body FROM ixl_deliveries WHERE scope_id=? AND destination_id=?
		AND delivery_id=? AND status IN ('accepted','abandoned','failed','blocked','retry')`,
		route["scope_id"], route["connection_id"], body["delivery_id"])
	if err != nil {
		return err
	}
	return require(stored != nil && jsonText(workerPublic(obj(decode(stored["body"])))) == jsonText(body), "divergent-delivery")
}
