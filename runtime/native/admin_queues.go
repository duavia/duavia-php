package main

import (
	"slices"
	"strings"
)

var admRegions = strings.Fields(`af-south-1 ap-east-1 ap-east-2 ap-northeast-1 ap-northeast-2 ap-northeast-3
    ap-south-1 ap-south-2 ap-southeast-1 ap-southeast-2 ap-southeast-3 ap-southeast-4 ap-southeast-5
    ap-southeast-6 ap-southeast-7 ca-central-1 ca-west-1 eu-central-1 eu-central-2 eu-north-1 eu-south-1 eu-south-2
    eu-west-1 eu-west-2 eu-west-3 il-central-1 me-central-1 me-south-1 mx-central-1 sa-east-1 us-east-1 us-east-2 us-west-1 us-west-2`)

func (a admRequest) aws(route M) (M, error) {
	aws := obj(a.body["aws"])
	mode, region, account := admText(aws["mode"]), admText(aws["region"]), admText(aws["account"])
	admCheck(slices.Contains(admRegions, region) && admMatches("[0-9]{12}", account), "invalid-aws-region")
	admCheck(mode == "combined" || mode == "sqs" || mode == "sns", "aws-route")
	queue := func(key string) any {
		name := admText(aws[key])
		if name == "" {
			return nil
		}
		admCheck(admMatches("[A-Za-z0-9_-]{1,80}", name), "invalid-queue-url")
		return "https://sqs." + region + ".amazonaws.com/" + account + "/" + name
	}
	if mode != "sqs" {
		admCheck(admMatches("[A-Za-z0-9_-]{1,256}", aws["topic"]), "invalid-sns-topic")
		route["topic_arn"] = "arn:aws:sns:" + region + ":" + account + ":" + str(aws["topic"])
		route["sns_dlq"] = queue("snsErrors")
	}
	if mode != "sns" {
		route["queue_url"], route["inbound_queue_url"] = queue("output"), queue("input")
		if route["queue_url"] != nil {
			route["sqs_dlq"] = queue("sqsErrors")
		}
	}
	output, input := route["queue_url"], route["inbound_queue_url"]
	admCheck(mode != "sns" || route["destination"] == nil, "aws-route")
	admCheck(mode != "sqs" || output != nil || input != nil, "aws-route")
	admCheck(mode != "combined" || output != nil && route["sns_dlq"] != nil, "aws-route")
	admCheck(output == nil || route["destination"] != nil && route["sqs_dlq"] != nil, "aws-route")
	auth := M{"region": region}
	switch aws["auth"] {
	case "keep":
		old, err := a.retained(str(route["connection_id"]), "aws")
		if err != nil {
			return nil, err
		}
		old["region"] = region
		return old, nil
	case "iam":
		return auth, nil
	case "keys":
		admCheck(admMatches("[A-Za-z0-9]{16,128}", aws["accessKeyId"]) &&
			admMatches("[A-Za-z0-9+/=]{32,128}", aws["secretAccessKey"]), "aws-key-invalid")
		auth["accessKeyId"], auth["secretAccessKey"] = aws["accessKeyId"], aws["secretAccessKey"]
		if session := admText(aws["sessionToken"]); session != "" {
			admCheck(admSecret(session, 8192), "aws-key-invalid")
			auth["sessionToken"] = session
		}
		return auth, nil
	}
	return nil, fault(422, "aws-key-required")
}

func (a admRequest) cloudflare(route M) (M, error) {
	cf := obj(a.body["cloudflare"])
	account := admText(cf["account"])
	admCheck(admMatches("[A-Fa-f0-9]{32}", account), "cloudflare-config")
	for option, column := range map[string]string{"input": "inbound_queue_url", "output": "queue_url"} {
		if id := admText(cf[option]); id != "" {
			admCheck(admMatches("[A-Fa-f0-9]{32}", id), "cloudflare-config")
			route[column] = "https://api.cloudflare.com/client/v4/accounts/" + strings.ToLower(account) + "/queues/" + strings.ToLower(id)
		}
	}
	admCheck(route["queue_url"] != route["inbound_queue_url"], "duplicate-queue")
	secret := admText(cf["token"])
	if secret == "" {
		saved, err := a.retained(str(route["connection_id"]), "cloudflare")
		if err != nil {
			return nil, err
		}
		secret = str(saved["token"])
	}
	admCheck(admSecret(secret, 2048), "cloudflare-token")
	return M{"token": secret}, nil
}
