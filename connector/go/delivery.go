package main

import (
	"math"
	"math/rand/v2"
)

type dispatchRequest struct {
	Channel   string `json:"channel"`
	FromQueue bool   `json:"from_queue"`
	Event     bool   `json:"event"`
	Topic     bool   `json:"topic"`
	Queue     bool   `json:"queue"`
}

func dispatch(wire *protocol, route dispatchRequest) error {
	if route.Channel == "network" {
		return errProtocol
	}
	transport := "https"
	if !route.FromQueue && route.Event {
		if route.Channel == "cloudflare" || route.Channel == "aws" && (route.Topic || route.Queue) {
			transport = route.Channel
		}
	}
	if err := wire.send(map[string]string{"transport": transport}); err != nil {
		return err
	}
	for {
		var job deliveryRequest
		if err := wire.receive(&job); err != nil {
			return err
		}
		if err := deliver(wire, job); err != nil {
			return err
		}
		if job.Action == "finish" {
			return nil
		}
	}
}

type deliveryRequest struct {
	Action          string            `json:"action"`
	URL             string            `json:"url"`
	Address         string            `json:"address"`
	Method          string            `json:"method"`
	Headers         map[string]string `json:"headers"`
	Body            []byte            `json:"body"`
	Timeout         float64           `json:"timeout"`
	Connect         float64           `json:"connect"`
	Maximum         int64             `json:"maximum"`
	State           string            `json:"state"`
	Failures        int               `json:"failures"`
	After           int64             `json:"after"`
	MaxAttempts     int               `json:"max_attempts"`
	RetrySeconds    int64             `json:"retry_seconds"`
	RetryCapSeconds int64             `json:"retry_cap_seconds"`
	LeaseSeconds    int64             `json:"lease_seconds"`
}

func deliver(wire *protocol, job deliveryRequest) error {
	switch job.Action {
	case "http":
		return wire.send(sendHTTP(job))
	case "queueRetry":
		if job.Failures < 0 || job.RetrySeconds < 1 || job.RetryCapSeconds < 1 {
			return errProtocol
		}
		delay := min(86400, job.RetryCapSeconds, job.RetrySeconds<<min(job.Failures, 30))
		return wire.send(map[string]int64{"delay": delay})
	case "finish":
		if job.State == "" || job.LeaseSeconds < 1 {
			return errProtocol
		}
		state, delay := job.State, job.LeaseSeconds
		if state == "retry" {
			if job.Failures < 0 || job.MaxAttempts < 1 || job.After < 0 ||
				job.RetrySeconds < 1 || job.RetryCapSeconds < 1 {
				return errProtocol
			}
			if job.Failures >= job.MaxAttempts-1 {
				state = "failed"
			}
			retry := math.Ldexp(float64(job.RetrySeconds), min(job.Failures, 30))
			jitter := math.RoundToEven(retry * (0.8 + 0.4*rand.Float64()))
			delay = max(job.After, int64(min(float64(job.RetryCapSeconds), jitter)))
		}
		return wire.send(map[string]any{"state": state, "delay": delay})
	default:
		return errProtocol
	}
}
