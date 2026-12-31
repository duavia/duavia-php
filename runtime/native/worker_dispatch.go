package main

import (
	"context"
	"sync"
	"time"
)

type routeWork struct {
	pending bool
	active int
	turn   int
	busy   map[string]bool
	next   map[string]time.Time
}

type workerScheduler struct {
	waiting map[[2]string]bool
	mu      sync.Mutex
	slots   chan struct{}
	work    map[[2]string]*routeWork
	metrics map[[2]string]M
}

func (s *Server) workerDispatch(ctx context.Context) error {
	queue := &workerScheduler{slots: make(chan struct{}, 32), work: map[[2]string]*routeWork{}, metrics: map[[2]string]M{}}
	queue.waiting=map[[2]string]bool{}
	var ready map[[2]string]bool
	ticker:=time.NewTicker(500*time.Millisecond)
	defer ticker.Stop()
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
			if ready!=nil && !ready[[2]string{str(route["scope_id"]),str(route["connection_id"])}] {continue}
			queue.schedule(ctx, s, route, settings,ready!=nil)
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
		case <-ticker.C:
			ready=nil
		case <-s.wake.dispatch:
			ready=s.wake.scheduled()
		}
	}
	return nil
}

func (q *workerScheduler) schedule(ctx context.Context, s *Server, route, settings M, immediate bool) {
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
	if !immediate && (route["channel"] == "aws" || route["channel"] == "cloudflare") {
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
			if immediate {work.pending=true}
			return
		}
		if work.busy[kind] || work.next[kind].After(time.Now()) {
			continue
		}
		select {
		case q.slots <- struct{}{}:
		default:
			if immediate {q.waiting[pair]=true}
			return
		}
		work.active++
		if kind != "send" {
			work.busy[kind] = true
		}
		go func() {
			sent:=false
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
						sent=err==nil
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
			<-q.slots
			if sent || work.pending {s.wake.schedule(pair);work.pending=false}
			for key:=range q.waiting {s.wake.schedule(key);delete(q.waiting,key)}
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
