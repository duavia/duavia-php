package main

import (
	"context"
	"strings"

	"github.com/aws/aws-sdk-go-v2/aws"
	"github.com/aws/aws-sdk-go-v2/service/sns"
	"github.com/aws/aws-sdk-go-v2/service/sqs"
)

func workerPolicy(attrs map[string]string, queue, topic string) error {
	entries := arr(obj(decode(attrs["Policy"]))["Statement"])
	matched := false
	for _, entry := range entries {
		rule := obj(entry)
		if rule["Effect"] != "Allow" {
			continue
		}
		actor := obj(rule["Principal"])
		if len(actor) != 1 || rule["Resource"] != awsARN(queue) || !strings.EqualFold(str(rule["Action"]), "sqs:sendmessage") {
			return fault(422, "queue-access")
		}
		if topic != "" {
			arn := ""
			for k, v := range obj(obj(rule["Condition"])["ArnEquals"]) {
				if strings.EqualFold(k, "aws:sourcearn") {
					arn = str(v)
				}
			}
			if actor["Service"] != "sns.amazonaws.com" || arn != topic {
				return fault(422, "sns-principal")
			}
		} else if !awsIAMRole.MatchString(str(actor["AWS"])) {
			return fault(422, "inbound-producer")
		}
		matched = true
	}
	return require(matched && attrs["RedrivePolicy"] != "", "sqs-policy")
}

func (w *awsWorker) outbound(ctx context.Context, r M) (int, error) {
	q, topic := str(r["queue_url"]), str(r["topic_arn"])
	if topic != "" {
		page, err := w.topic.ListSubscriptionsByTopic(ctx, &sns.ListSubscriptionsByTopicInput{TopicArn: aws.String(topic)})
		if err != nil {
			return 0, err
		}
		if page.NextToken != nil || len(page.Subscriptions) != 1 {
			return 0, fault(422, "dedicated-topic")
		}
		sub := page.Subscriptions[0]
		if q != "" && (aws.ToString(sub.Protocol) != "sqs" || aws.ToString(sub.Endpoint) != awsARN(q)) {
			return 0, fault(422, "invalid-subscription")
		}
		detail, err := w.topic.GetSubscriptionAttributes(ctx, &sns.GetSubscriptionAttributesInput{SubscriptionArn: sub.SubscriptionArn})
		if err != nil {
			return 0, err
		}
		attrs := detail.Attributes
		if dlq := str(r["sns_dlq"]); dlq != "" && obj(decode(attrs["RedrivePolicy"]))["deadLetterTargetArn"] != awsARN(dlq) {
			return 0, fault(422, "sns-dead-letter")
		}
		if _, filtered := attrs["FilterPolicy"]; q != "" && (filtered || attrs["RawMessageDelivery"] != "true") {
			return 0, fault(422, "invalid-raw-delivery")
		}
	}
	if q == "" {
		return 262144, nil
	}
	attrs, err := w.attributes(ctx, q, "Policy", "RedrivePolicy", "MaximumMessageSize")
	if err != nil {
		return 0, err
	}
	if err = workerPolicy(attrs, q, topic); err != nil {
		return 0, err
	}
	if obj(decode(attrs["RedrivePolicy"]))["deadLetterTargetArn"] != awsARN(str(r["sqs_dlq"])) {
		return 0, fault(422, "sqs-dead-letter")
	}
	maximum := num(attrs["MaximumMessageSize"])
	if topic != "" {
		maximum = min(maximum, 262144)
	}
	return maximum, nil
}

func (s *Server) workerAWSValidate(ctx context.Context, route, id M) error {
	topic, q, incoming := str(route["topic_arn"]), str(route["queue_url"]), str(route["inbound_queue_url"])
	if topic == "" && q == "" && incoming == "" || (q == "") != (str(route["sqs_dlq"]) == "") ||
		topic == "" && str(route["sns_dlq"]) != "" || topic != "" && q != "" && str(route["sns_dlq"]) == "" {
		return fault(422, "invalid-queue-configuration")
	}
	w, err := s.workerAWS(ctx, nil, route, id)
	if err != nil {
		return err
	}
	if topic != "" || q != "" {
		if _, err = w.outbound(ctx, route); err != nil {
			return err
		}
	}
	if incoming != "" {
		attrs, err := w.attributes(ctx, incoming, "Policy", "RedrivePolicy")
		if err != nil {
			return err
		}
		if err = workerPolicy(attrs, incoming, ""); err != nil {
			return err
		}
	}
	_, err = w.depth(ctx, route)
	return err
}

func (w *awsWorker) depth(ctx context.Context, route M) (M, error) {
	metrics := M{}
	for _, k := range []string{"sns_dlq", "sqs_dlq"} {
		if q := str(route[k]); q != "" {
			attrs, err := w.attributes(ctx, q, "ApproximateNumberOfMessages")
			if err != nil {
				return nil, err
			}
			metrics[k] = num(attrs["ApproximateNumberOfMessages"])
		}
	}
	return metrics, nil
}

func (s *Server) workerAWSMonitor(ctx context.Context, route M) (M, error) {
	id, err := s.workerQueueIdentity(route)
	if err != nil {
		return nil, err
	}
	w, err := s.workerAWS(ctx, nil, route, id)
	if err != nil {
		return nil, err
	}
	return w.depth(ctx, route)
}

func (s *Server) workerAWSConsume(ctx context.Context, route, settings M, kind string) error {
	id, err := s.workerQueueIdentity(route)
	if err != nil {
		return err
	}
	w, err := s.workerAWS(ctx, nil, route, id)
	if err != nil {
		return err
	}
	q := str(route[kind])
	if kind == "inbound_queue_url" {
		attrs, err := w.attributes(ctx, q, "Policy", "RedrivePolicy")
		if err != nil {
			return err
		}
		if err = workerPolicy(attrs, q, ""); err != nil {
			return err
		}
	}
	page, err := w.queue.ReceiveMessage(ctx, &sqs.ReceiveMessageInput{QueueUrl: aws.String(q), MaxNumberOfMessages: 1,
		WaitTimeSeconds: 1, VisibilityTimeout: int32(min(43200, num(settings["lease_seconds"])))})
	if err != nil {
		return err
	}
	for _, message := range page.Messages {
		body := obj(decode(aws.ToString(message.Body)))
		if err = s.workerQueued(ctx, route, settings, kind, body); err != nil {
			return err
		}
		_, err = w.queue.DeleteMessage(ctx, &sqs.DeleteMessageInput{QueueUrl: aws.String(q), ReceiptHandle: message.ReceiptHandle})
		if err != nil {
			return err
		}
	}
	return nil
}
