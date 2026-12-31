import json
import re
from .aws_identity import Clients, arn
from .db import Fault


def route_key(route):
    if route["channel"] != "aws" or not (route["topic_arn"] or route["queue_url"]):
        return route["destination"]
    key = json.dumps([route["topic_arn"], route["queue_url"], route["destination"]], separators=(",", ":"))
    if len(key) > 2048:
        raise Fault(422, "aws-route-too-long")
    return key


def check_policy(attributes, queue, topic=None):
    statements = json.loads(attributes.get("Policy", "{}")).get("Statement", [])
    matched = False
    for rule in statements:
        if rule.get("Effect") != "Allow":
            continue
        actor = rule.get("Principal")
        if not isinstance(actor, dict) or rule.get("Resource") != arn(queue) or rule.get("Action", "").lower() != "sqs:sendmessage":
            raise Fault(422, "queue-access")
        if topic:
            conditions = rule.get("Condition", {}).get("ArnEquals", {})
            source = any(key.lower() == "aws:sourcearn" and value == topic for key, value in conditions.items())
            if not source or actor != {"Service": "sns.amazonaws.com"}:
                raise Fault(422, "sns-principal")
        elif set(actor) != {"AWS"} or not re.fullmatch(r"arn:aws:iam::[0-9]{12}:role/[a-zA-Z0-9_+=,.@/-]+", actor["AWS"]):
            raise Fault(422, "inbound-producer")
        matched = True
    if not matched or not attributes.get("RedrivePolicy"):
        raise Fault(422, "sqs-policy")


def subscription(clients, topic, queue, sns_dlq):
    service = clients.sns(topic)
    page = service.list_subscriptions_by_topic(TopicArn=topic)
    if page.get("NextToken") or len(page["Subscriptions"]) != 1:
        raise Fault(422, "dedicated-topic")
    sub = page["Subscriptions"][0]
    if queue and (sub["Protocol"] != "sqs" or sub["Endpoint"] != arn(queue)):
        raise Fault(422, "invalid-subscription")
    details = service.get_subscription_attributes(SubscriptionArn=sub["SubscriptionArn"])["Attributes"]
    dead = json.loads(details.get("RedrivePolicy", "{}")).get("deadLetterTargetArn")
    if sns_dlq and dead != arn(sns_dlq):
        raise Fault(422, "sns-dead-letter")
    if queue and (details.get("RawMessageDelivery") != "true" or "FilterPolicy" in details):
        raise Fault(422, "invalid-raw-delivery")


def outbound(clients, topic, queue, sns_dlq, sqs_dlq):
    if topic:
        subscription(clients, topic, queue, sns_dlq)
    if not queue:
        return 262144
    info = clients.attributes(queue, "Policy", "RedrivePolicy", "MaximumMessageSize")
    check_policy(info, queue, topic)
    if json.loads(info["RedrivePolicy"])["deadLetterTargetArn"] != arn(sqs_dlq):
        raise Fault(422, "sqs-dead-letter")
    size = int(info["MaximumMessageSize"])
    return min(262144, size) if topic else size


def validate(topic, queue, inbound, sns_dlq, sqs_dlq, identity):
    if not (topic or queue or inbound) or bool(queue) != bool(sqs_dlq) or sns_dlq and not topic:
        raise Fault(422, "invalid-queue-configuration")
    if topic and queue and not sns_dlq:
        raise Fault(422, "sns-dead-letter")
    urls = [url for url in (queue, inbound, sns_dlq, sqs_dlq) if url]
    if len(set(urls)) != len(urls):
        raise Fault(422, "duplicate-queue")
    clients = Clients(identity)
    if queue or topic:
        outbound(clients, topic, queue, sns_dlq, sqs_dlq)
    if inbound:
        check_policy(clients.attributes(inbound, "Policy", "RedrivePolicy"), inbound)
    for dead_letter in (sns_dlq, sqs_dlq):
        if dead_letter:
            clients.depth(dead_letter)


def publish(clients, route, body):
    topic, queue = route["topic_arn"], route["queue_url"]
    limit = outbound(clients, topic, queue, route["sns_dlq"], route["sqs_dlq"])
    if len(body.encode("utf-8")) > limit:
        return "failed", None, "message-too-large", 0
    if topic:
        clients.sns(topic).publish(TopicArn=topic, Message=body)
    else:
        clients.sqs(queue).send_message(QueueUrl=queue, MessageBody=body)
    return "queued" if queue else "published", None, None, 0


def receive(clients, queue, inbound, lease):
    if inbound:
        check_policy(clients.attributes(queue, "Policy", "RedrivePolicy"), queue)
    return clients.sqs(queue).receive_message(QueueUrl=queue, MaxNumberOfMessages=1, WaitTimeSeconds=1,
                                              VisibilityTimeout=min(43200, lease)).get("Messages", [])
