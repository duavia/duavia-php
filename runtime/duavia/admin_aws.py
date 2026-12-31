import json
import re
from functools import lru_cache

import boto3

from .admin_session import random_id
from .aws_channels import route_key
from .db import Fault
from .shape import require


@lru_cache(maxsize=1)
def regions():
    session = boto3.Session()
    return sorted(set(session.get_available_regions("sqs")).intersection(session.get_available_regions("sns")))


def options(cur, actor):
    actor.require("Admin")
    cur.execute("""SELECT DISTINCT connection_id FROM ixl_credentials WHERE scope_id=%s AND kind='aws'
                   AND status='active' AND revoked_at IS NULL AND valid_from<=UTC_TIMESTAMP(6)
                   AND (expires_at IS NULL OR expires_at>UTC_TIMESTAMP(6))""", (actor.scope,))
    return dict(regions=regions(), configured=[row["connection_id"] for row in cur.fetchall()])


def identity(cur, db, scope, connection, aws):
    mode, region = aws.get("auth"), aws["region"]
    if mode == "keep":
        cur.execute("""SELECT material FROM ixl_credentials WHERE scope_id=%s AND connection_id=%s
                       AND kind='aws' AND status='active' AND revoked_at IS NULL AND valid_from<=UTC_TIMESTAMP(6)
                       AND (expires_at IS NULL OR expires_at>UTC_TIMESTAMP(6)) ORDER BY valid_from DESC LIMIT 1 FOR UPDATE""",
                    (scope, connection))
        row = cur.fetchone()
        if not row:
            raise Fault(409, "aws-key-required")
        stored = json.loads(db.open(row["material"]))
        stored["region"] = region
        return stored
    if mode == "iam":
        return dict(region=region)
    require(mode == "keys", "aws-key-required")
    key, secret, token = aws.get("accessKeyId", ""), aws.get("secretAccessKey", ""), aws.get("sessionToken")
    require(re.fullmatch(r"[A-Za-z0-9]{16,128}", key) and re.fullmatch(r"[A-Za-z0-9+/=]{32,128}", secret), "aws-key-invalid")
    result = dict(region=region, accessKeyId=key, secretAccessKey=secret)
    if token:
        require(re.fullmatch(r"[!-~]{1,8192}", token), "aws-key-invalid")
        result["sessionToken"] = token
    return result


def route(cur, db, actor, connection, body, transport):
    if body["channel"] == "https":
        return (None,) * 5, None
    aws = body.get("aws")
    require(isinstance(aws, dict), "aws-route")
    region, account, mode = aws.get("region"), aws.get("account", ""), aws.get("mode")
    require(region in regions() and re.fullmatch("[0-9]{12}", account), "invalid-aws-region")
    require(mode in ("sns", "sqs", "combined"), "aws-route")

    def queue(key):
        value = aws.get(key)
        if not value:
            return None
        require(re.fullmatch(r"[A-Za-z0-9_-]{1,80}", value), "invalid-queue-url")
        return f"https://sqs.{region}.amazonaws.com/{account}/{value}"

    topic = None
    if mode in ("sns", "combined"):
        name = aws.get("topic", "")
        require(re.fullmatch(r"[A-Za-z0-9_-]{1,256}", name), "invalid-sns-topic")
        topic = f"arn:aws:sns:{region}:{account}:{name}"
    output = queue("output") if mode != "sns" else None
    incoming = queue("input") if mode != "sns" else None
    sns_errors = queue("snsErrors") if topic else None
    sqs_errors = queue("sqsErrors") if output else None
    destination = body.get("destination")
    require(mode != "sns" or not destination, "aws-route")
    require(mode != "sqs" or incoming or output, "aws-route")
    require(mode != "combined" or output and sns_errors, "aws-route")
    require(not output or destination and sqs_errors, "aws-route")
    route_key(dict(channel="aws", topic_arn=topic, queue_url=output, destination=destination))
    if output or incoming:
        urls = tuple(v for v in (output, incoming) if v)
        cur.execute("""SELECT connection_id FROM ixl_connections WHERE NOT (scope_id=%s AND connection_id=%s)
                       AND (queue_url IN %s OR inbound_queue_url IN %s) LIMIT 1 FOR UPDATE""",
                    (actor.scope, connection, urls, urls))
        if cur.fetchone():
            raise Fault(409, "queue-owner")
    credentials = identity(cur, db, actor.scope, connection, aws)
    route_values = (topic, output, incoming, sns_errors, sqs_errors)
    transport.validate_queues(*route_values, credentials)
    return route_values, credentials


def store(cur, db, scope, connection, credentials):
    cur.execute("""SELECT material, (valid_from<=UTC_TIMESTAMP(6) AND revoked_at IS NULL
                   AND (expires_at IS NULL OR expires_at>UTC_TIMESTAMP(6))) AS usable
                   FROM ixl_credentials WHERE scope_id=%s AND connection_id=%s
                   AND kind='aws' AND status='active' ORDER BY valid_from DESC FOR UPDATE""", (scope, connection))
    previous = cur.fetchall()
    if credentials and len(previous) == 1 and previous[0]["usable"] and credentials == json.loads(db.open(previous[0]["material"])):
        return
    if previous:
        cur.execute("""UPDATE ixl_credentials SET revoked_at=UTC_TIMESTAMP(6),status='revoked' WHERE scope_id=%s
                    AND connection_id=%s AND kind='aws' AND status='active'""", (scope, connection))
    if credentials:
        cur.execute("""INSERT INTO ixl_credentials(scope_id,connection_id,credential_id,kind,key_id,material)
                       VALUES(%s,%s,%s,'aws',%s,%s)""",
                    (scope, connection, random_id(), db.key_id, db.seal(json.dumps(credentials))))
