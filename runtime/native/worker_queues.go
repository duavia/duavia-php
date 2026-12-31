package main

import (
	"context"
	"encoding/base64"
	"regexp"
)

var workerCF = regexp.MustCompile(`^https://api\.cloudflare\.com/client/v4/accounts/[a-fA-F0-9]{32}/queues/([a-fA-F0-9]{32})$`)

func (s *Server) workerQueueIdentity(route M) (M, error) {
	_, raw, err := s.workerSecret(route, str(route["channel"]))
	if err != nil {
		return nil, err
	}
	identity := obj(decode(raw))
	if identity == nil {
		return nil, fault(403, "queue-credential")
	}
	return identity, nil
}

func (s *Server) workerValidateQueues(ctx context.Context, route, identity M) error {
	if route["channel"] == "aws" {
		return s.workerAWSValidate(ctx, route, identity)
	}
	if route["channel"] != "cloudflare" {
		return fault(422, "queue-channel")
	}
	input, output := str(route["inbound_queue_url"]), str(route["queue_url"])
	if input == output || output == "" && str(route["destination"]) != "" {
		return fault(422, "cloudflare-config")
	}
	for _, queue := range []string{input, output} {
		if queue == "" {
			continue
		}
		result, _, err := s.workerCFCall(ctx, nil, identity, queue, "", nil)
		if err != nil {
			return err
		}
		if result["queue_id"] != workerCF.FindStringSubmatch(queue)[1] {
			return fault(422, "cloudflare-queue")
		}
	}
	return nil
}

func (s *Server) workerCFCall(ctx context.Context, p *workerPipe, identity M, queue, suffix string, payload M) (M, M, error) {
	if !workerCF.MatchString(queue) || str(identity["token"]) == "" {
		return nil, nil, fault(403, "cloudflare-token")
	}
	headers := M{"Authorization": "Bearer " + str(identity["token"]), "Content-Type": "application/json"}
	method := "GET"
	var body []byte
	if payload != nil {
		method = "POST"
		body = []byte(jsonText(payload))
	}
	reply, err := s.workerFetch(ctx, p, method, queue+suffix, headers, body, 4<<20, 4, 14, workerExternal)
	if err != nil {
		return nil, reply, err
	}
	status := num(reply["status"])
	if status == 401 || status == 403 {
		return nil, reply, fault(403, "cloudflare-token")
	}
	if status >= 500 || status == 408 || status == 425 || status == 429 {
		return nil, reply, fault(503, "cloudflare-service")
	}
	data := obj(decode(reply["body"]))
	if status < 200 || status >= 300 || !yes(data["success"]) {
		return nil, reply, fault(422, "cloudflare-queue")
	}
	return obj(data["result"]), reply, nil
}

func (s *Server) workerCloudPublish(ctx context.Context, p *workerPipe, route, job M) workerOutcome {
	identity, err := s.workerQueueIdentity(route)
	if err != nil {
		return workerFailure(err)
	}
	event := workerPublic(obj(decode(job["body"])))
	if len(jsonText(event)) > 128000 {
		return workerOutcome{"failed", 0, "message-too-large", 0}
	}
	_, reply, err := s.workerCFCall(ctx, p, identity, str(route["queue_url"]), "/messages", M{"body": event, "content_type": "json"})
	if err != nil {
		outcome := workerFailure(err)
		outcome.status, outcome.after = num(reply["status"]), num(reply["after"])
		return outcome
	}
	state := "published"
	if str(route["destination"]) != "" {
		state = "queued"
	}
	return workerOutcome{state, num(reply["status"]), "", 0}
}

func workerCloudBody(message M) M {
	raw := str(message["body"])
	switch obj(message["metadata"])["CF-Content-Type"] {
	case "text":
		return obj(decode(raw))
	case nil, "bytes", "json":
		plain, err := base64.StdEncoding.DecodeString(raw)
		if err == nil {
			return obj(decode(plain))
		}
	}
	return nil
}

func (s *Server) workerCloudConsume(ctx context.Context, route, settings M, kind string) (int, error) {
	id, err := s.workerQueueIdentity(route)
	if err != nil {
		return 0, err
	}
	queue := str(route[kind])
	size := 1
	if kind == "inbound_queue_url" {
		size = 10
	}
	pull := M{"batch_size": size, "visibility_timeout_ms": min(43200, num(settings["lease_seconds"])) * 1000}
	result, reply, err := s.workerCFCall(ctx, nil, id, queue, "/messages/pull", pull)
	if err != nil {
		return num(reply["after"]), err
	}
	messages := arr(result["messages"])
	if len(messages) == 0 {
		return 4, nil
	}
	acks, retries := []M{}, []M{}
	for _, item := range messages {
		msg := obj(item)
		token := M{"lease_id": msg["lease_id"]}
		if err = s.workerQueued(ctx, route, settings, kind, workerCloudBody(msg)); err == nil {
			acks = append(acks, token)
			continue
		}
		delay, err := s.workerCommand(ctx, nil, M{"action": "queueRetry", "failures": max(0, num(msg["attempts"])-1),
			"retry_seconds": settings["retry_seconds"], "retry_cap_seconds": settings["retry_cap_seconds"]})
		if err != nil {
			return 0, err
		}
		token["delay_seconds"] = delay["delay"]
		retries = append(retries, token)
	}
	saved, reply, err := s.workerCFCall(ctx, nil, id, queue, "/messages/ack", M{"acks": acks, "retries": retries})
	if err != nil {
		return num(reply["after"]), err
	}
	if len(retries) > 0 || len(arr(saved["warnings"])) > 0 || saved["ackCount"] != nil && num(saved["ackCount"]) != len(acks) {
		return 0, fault(503, "cloudflare-queue")
	}
	return 0, nil
}
