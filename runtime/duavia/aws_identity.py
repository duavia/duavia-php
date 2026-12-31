import json
import re

import boto3
from botocore.config import Config

from . import native_transport
from .db import Fault
from .webhooks import Secrets


def credentials(db, route):
    keys = Secrets(db, route["scope_id"], route["connection_id"])
    item = keys.get("aws")
    if not item:
        raise Fault(403, "aws-credential")
    return Clients(json.loads(db.open(item["material"])))


class Clients:
    def __init__(self, identity):
        self.region = identity.get("region", "")
        options = {}
        if any(identity.get(key) for key in ("accessKeyId", "secretAccessKey", "sessionToken")):
            if not identity.get("accessKeyId") or not identity.get("secretAccessKey"):
                raise Fault(422, "aws-credential")
            options = {"aws_access_key_id": identity["accessKeyId"],
                       "aws_secret_access_key": identity["secretAccessKey"],
                       "aws_session_token": identity.get("sessionToken") or None}
        self.session = boto3.Session(region_name=self.region, **options)
        self.clients = {}

    def service(self, service, region):
        if region != self.region or region not in self.session.get_available_regions(service):
            raise Fault(422, "invalid-aws-region")
        if service not in self.clients:
            config = Config(connect_timeout=4, read_timeout=6, retries={"total_max_attempts": 1},
                            ignore_configured_endpoint_urls=True)
            client = self.session.client(service, region_name=region, config=config)
            if native_transport.enabled():
                client.meta.events.register_first("before-send." + service, native_transport.aws_send)
            self.clients[service] = client
        return self.clients[service]

    def sqs(self, queue):
        return self.service("sqs", arn(queue).split(":")[3])

    def sns(self, topic):
        match = re.fullmatch(r"arn:aws:sns:([a-z0-9-]+):[0-9]{12}:[A-Za-z0-9_-]{1,256}", topic or "")
        if not match:
            raise Fault(422, "invalid-sns-topic")
        return self.service("sns", match[1])

    def attributes(self, queue, *names):
        return self.sqs(queue).get_queue_attributes(QueueUrl=queue, AttributeNames=list(names))["Attributes"]

    def depth(self, queue):
        return int(self.attributes(queue, "ApproximateNumberOfMessages")["ApproximateNumberOfMessages"])


def arn(url):
    match = re.fullmatch(r"https://sqs\.([a-z0-9-]+)\.amazonaws\.com/([0-9]{12})/([A-Za-z0-9_-]{1,80})", url or "")
    if not match:
        raise Fault(422, "invalid-queue-url")
    return "arn:aws:sqs:" + ":".join(match.groups())
