package main

import (
	"context"
	"sync"
	"time"
)

type routeWork struct {
	active int
	turn   int
	busy   map[string]bool
	next   map[string]time.Time
}

type workerScheduler struct {
	mu      sync.Mutex
	slots   chan struct{}
	work    map[[2]string]*routeWork
	metrics map[[2]string]M
}

func (s *Server) workerDispatch(ctx context.Context) error {
	queue := &workerScheduler{slots: make(chan struct{}, 32), work: map[[2]string]*routeWork{}, metrics: map[[2]string]M{}}
	for ctx.Err() == nil && s.running() {
		routes, err := rows(s.SQL, `SELECT c.* FROM ixl_connections c JOIN ixl_scopes s USING(scope_id)
			WHERE s.status='active' AND c.status='active' ORDER BY c.scope_id,c.connection_id`)
		if err != nil {
			return err
		}
		settings, err := workerSetting(s.SQL)
		if err != nil {
			return err
		}
		for _, route := range routes {
			queue.schedule(ctx, s, route, settings)
		}
		queue.mu.Lock()
		snapshot := map[string]M{}
		for pair, gauges := range queue.metrics {
			if snapshot[pair[0]] == nil {
				snapshot[pair[0]] = M{}
			}
			copy := M{}
			for k, v := range gauges {
				copy[k] = v
			}
			snapshot[pair[0]][pair[1]] = copy
		}
		queue.mu.Unlock()
		s.update(M{"queue_metrics": snapshot})
		select {
		case <-ctx.Done():
			return nil
		case <-time.After(500 * time.Millisecond):
		}
	}
	return nil
}

func (q *workerScheduler) schedule(ctx context.Context, s *Server, route, settings M) {
	pair := [2]string{str(route["scope_id"]), str(route["connection_id"])}
	q.mu.Lock()
	defer q.mu.Unlock()
	work := q.work[pair]
	if work == nil {
		work = &routeWork{busy: map[string]bool{}, next: map[string]time.Time{}}
		q.work[pair] = work
		q.metrics[pair] = M{}
	}
	tasks := []string{"send"}
	if route["channel"] == "aws" || route["channel"] == "cloudflare" {
		if route["queue_url"] != nil && route["destination"] != nil {
			tasks = append(tasks, "queue_url")
		}
		if route["inbound_queue_url"] != nil {
			tasks = append(tasks, "inbound_queue_url")
		}
		if route["channel"] == "aws" && (route["sns_dlq"] != nil || route["sqs_dlq"] != nil) {
			tasks = append(tasks, "monitor")
		}
	}
	start := work.turn % len(tasks)
	work.turn = start + 1
	for i := range tasks {
		kind := tasks[(i+start)%len(tasks)]
		if work.active >= num(settings["parallel_deliveries"]) {
			return
		}
		if work.busy[kind] || work.next[kind].After(time.Now()) {
			continue
		}
		select {
		case q.slots <- struct{}{}:
		default:
			return
		}
		work.active++
		if kind != "send" {
			work.busy[kind] = true
		}
		go func() {
			defer func() { <-q.slots }()
			run, cancel := context.WithTimeout(ctx, time.Duration(num(settings["lease_seconds"]))*time.Second)
			defer cancel()
			var err error
			var delay int
			var gauges M
			if s.running() {
				switch kind {
				case "send":
					var job M
					job, err = s.workerLease(route, settings, nil)
					if err == nil && job != nil {
						err = s.workerSend(run, job, settings, false)
					}
				case "monitor":
					gauges, err = s.workerAWSMonitor(run, route)
					delay = 30
				default:
					if route["channel"] == "cloudflare" {
						delay, err = s.workerCloudConsume(run, route, settings, kind)
					} else {
						err = s.workerAWSConsume(run, route, settings, kind)
					}
				}
			}
			q.mu.Lock()
			defer q.mu.Unlock()
			work.active--
			delete(work.busy, kind)
			for k, v := range gauges {
				q.metrics[pair][k] = v
			}
			if err != nil {
				q.metrics[pair]["queue_errors"] = num(q.metrics[pair]["queue_errors"]) + 1
				delay = max(delay, num(settings["retry_seconds"]))
			}
			if delay > 0 {
				work.next[kind] = time.Now().Add(time.Duration(delay) * time.Second)
			}
		}()
	}
}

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
