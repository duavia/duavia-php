package main

import (
	"bytes"
	"context"
	"errors"
	"io"
	"net/http"
	"regexp"
	"strings"

	"github.com/aws/aws-sdk-go-v2/aws"
	awsconfig "github.com/aws/aws-sdk-go-v2/config"
	"github.com/aws/aws-sdk-go-v2/credentials"
	"github.com/aws/aws-sdk-go-v2/service/sns"
	"github.com/aws/aws-sdk-go-v2/service/sqs"
	sqstypes "github.com/aws/aws-sdk-go-v2/service/sqs/types"
)

type awsWorker struct {
	p      *workerPipe
	s      *Server
	queue  *sqs.Client
	topic  *sns.Client
	region string
}

var awsQueueURL = regexp.MustCompile(`^https://sqs\.([a-z0-9-]+)\.amazonaws\.com/([0-9]{12})/([a-zA-Z0-9_-]{1,80})$`)
var awsTopicARN = regexp.MustCompile(`^arn:aws:sns:([a-z0-9-]+):[0-9]{12}:[a-zA-Z0-9_-]{1,256}$`)
var awsIAMRole = regexp.MustCompile(`^arn:aws:iam::[0-9]{12}:role/[a-zA-Z0-9_+=,.@/-]+$`)

func (w *awsWorker) Do(req *http.Request) (*http.Response, error) {
	host := req.URL.Host
	if host != "sns."+w.region+".amazonaws.com" && host != "sqs."+w.region+".amazonaws.com" {
		return nil, fault(403, "aws-host")
	}
	headers := M{}
	for k, values := range req.Header {
		headers[k] = strings.Join(values, ", ")
	}
	if req.Host != "" {
		headers["Host"] = req.Host
	}
	var raw []byte
	if req.Body != nil {
		defer req.Body.Close()
		data, err := io.ReadAll(io.LimitReader(req.Body, 4<<20))
		if err != nil {
			return nil, err
		}
		raw = data
	}
	reply, err := w.s.workerFetch(req.Context(), w.p, req.Method, req.URL.String(), headers, raw, 4<<20, 4, 10, workerExternal)
	if err != nil {
		return nil, err
	}
	body := reply["body"].([]byte)
	status := num(reply["status"])
	response := &http.Response{StatusCode: status, Status: str(status) + " " + http.StatusText(status),
		Header: make(http.Header), Body: io.NopCloser(bytes.NewReader(body)), ContentLength: int64(len(body)), Request: req}
	for k, v := range obj(reply["headers"]) {
		response.Header.Set(k, str(v))
	}
	return response, nil
}

func (s *Server) workerAWS(ctx context.Context, p *workerPipe, route, id M) (*awsWorker, error) {
	w := &awsWorker{s: s, p: p, region: str(id["region"])}
	if !regexp.MustCompile("^[a-z0-9-]{3,48}$").MatchString(w.region) {
		return nil, fault(422, "invalid-aws-region")
	}
	seen := map[string]bool{}
	for _, k := range []string{"queue_url", "inbound_queue_url", "sns_dlq", "sqs_dlq"} {
		q := str(route[k])
		if q == "" {
			continue
		}
		match := awsQueueURL.FindStringSubmatch(q)
		if match == nil || match[1] != w.region || seen[q] {
			return nil, fault(422, "invalid-queue-url")
		}
		seen[q] = true
	}
	if topic := str(route["topic_arn"]); topic != "" {
		match := awsTopicARN.FindStringSubmatch(topic)
		if match == nil || match[1] != w.region {
			return nil, fault(422, "invalid-sns-topic")
		}
	}
	opts := []func(*awsconfig.LoadOptions) error{awsconfig.WithRegion(w.region), awsconfig.WithRetryMaxAttempts(1)}
	if id["accessKeyId"] != nil || id["secretAccessKey"] != nil || id["sessionToken"] != nil {
		if str(id["accessKeyId"]) == "" || str(id["secretAccessKey"]) == "" {
			return nil, fault(403, "aws-credential")
		}
		opts = append(opts, awsconfig.WithCredentialsProvider(credentials.NewStaticCredentialsProvider(
			str(id["accessKeyId"]), str(id["secretAccessKey"]), str(id["sessionToken"]))))
	}
	cfg, err := awsconfig.LoadDefaultConfig(ctx, opts...)
	if err != nil {
		return nil, err
	}
	cfg.HTTPClient = w
	w.queue = sqs.NewFromConfig(cfg, func(o *sqs.Options) { o.BaseEndpoint = aws.String("https://sqs." + w.region + ".amazonaws.com") })
	w.topic = sns.NewFromConfig(cfg, func(o *sns.Options) { o.BaseEndpoint = aws.String("https://sns." + w.region + ".amazonaws.com") })
	return w, nil
}

func (w *awsWorker) attributes(ctx context.Context, q string, names ...string) (map[string]string, error) {
	args := &sqs.GetQueueAttributesInput{QueueUrl: aws.String(q)}
	for _, k := range names {
		args.AttributeNames = append(args.AttributeNames, sqstypes.QueueAttributeName(k))
	}
	out, err := w.queue.GetQueueAttributes(ctx, args)
	if err != nil {
		return nil, err
	}
	return out.Attributes, nil
}

func awsARN(q string) string {
	match := awsQueueURL.FindStringSubmatch(q)
	if match == nil {
		return ""
	}
	return "arn:aws:sqs:" + strings.Join(match[1:], ":")
}

func (s *Server) workerAWSPublish(ctx context.Context, p *workerPipe, route, job M) workerOutcome {
	id, err := s.workerQueueIdentity(route)
	if err != nil {
		return workerFailure(err)
	}
	w, err := s.workerAWS(ctx, p, route, id)
	if err != nil {
		return workerFailure(err)
	}
	limit, err := w.outbound(ctx, route)
	if err != nil {
		return awsFailure(err)
	}
	body := jsonText(workerPublic(obj(decode(job["body"]))))
	if len(body) > limit {
		return workerOutcome{"failed", 0, "message-too-large", 0}
	}
	if route["topic_arn"] != nil {
		_, err = w.topic.Publish(ctx, &sns.PublishInput{TopicArn: aws.String(str(route["topic_arn"])), Message: aws.String(body)})
	} else {
		_, err = w.queue.SendMessage(ctx, &sqs.SendMessageInput{QueueUrl: aws.String(str(route["queue_url"])), MessageBody: aws.String(body)})
	}
	if err != nil {
		return awsFailure(err)
	}
	if route["queue_url"] != nil {
		return workerOutcome{"queued", 0, "", 0}
	}
	return workerOutcome{"published", 0, "", 0}
}

func awsFailure(err error) workerOutcome {
	var response interface{ HTTPStatusCode() int }
	var issue interface{ ErrorCode() string }
	if errors.As(err, &response) {
		status := response.HTTPStatusCode()
		if status >= 500 || status == 429 || errors.As(err, &issue) && strings.HasPrefix(issue.ErrorCode(), "Throttl") {
			return workerOutcome{"retry", status, "aws-service", 0}
		}
		return workerOutcome{"failed", status, "aws-service", 0}
	}
	return workerFailure(err)
}
