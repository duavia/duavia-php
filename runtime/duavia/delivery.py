import json
from contextlib import nullcontext
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from time import monotonic

from botocore.exceptions import BotoCoreError, ClientError

from . import aws_channels as aws, cloudflare_queues as cloudflare, delivery_store as store, webhooks, native_transport
from .aws_identity import credentials
from .db import Db, Fault
from .events import publish
from .publication import Publication
from .rest_delivery import aws_body, public_event
from .retention import expire

POOL = ThreadPoolExecutor(max_workers=32, thread_name_prefix="ixl-send")
LOCK = Lock()
ACTIVE, METRICS, POLLS, NEXT = {}, {}, set(), {}


class Delivery(Publication):
    def validate(self, url):
        try:
            webhooks.resolve(url)
        except OSError:
            raise Fault(422, "unknown-host") from None

    def validate_queues(self, topic, queue, inbound, sns, sqs, identity):
        try:
            aws.validate(topic, queue, inbound, sns, sqs, identity)
        except (BotoCoreError, ClientError, KeyError, TypeError, AttributeError, ValueError):
            raise Fault(422, "invalid-queue-configuration") from None

    def can_export(self, scope, connection):
        return store.can_export(self.db, scope, connection)

    def metrics(self, scope):
        with LOCK:
            return {connection: dict(values) for (tenant, connection), values in METRICS.items() if tenant == scope}

    def expire(self):
        expire(self.db, store.limits(self.db))

    def dispatch(self):
        if not self.db.running():
            return
        with LOCK:
            snapshot = {}
            for (scope, connection), gauges in METRICS.items():
                snapshot.setdefault(scope, {})[connection] = dict(gauges)
        self.db.update_status(queue_metrics=snapshot)
        with self.db.sql().cursor() as cur:
            cur.execute("""SELECT c.* FROM ixl_connections c JOIN ixl_scopes s ON c.scope_id=s.scope_id
                WHERE s.status='active' AND c.status='active'""")
            routes = cur.fetchall()
        settings = store.limits(self.db)
        for route in routes:
            pair = route["scope_id"], route["connection_id"]
            tasks = ["send"]
            if route["channel"] in ("aws", "cloudflare"):
                if route["queue_url"] and route["destination"]:
                    tasks.append("queue_url")
                if route["inbound_queue_url"]:
                    tasks.append("inbound_queue_url")
                if route["channel"] == "aws" and NEXT.get((pair, "monitor"), 0) <= monotonic():
                    tasks.append("monitor")
            start = NEXT.get(pair, 0) % len(tasks)
            NEXT[pair] = start + 1
            for kind in tasks[start:] + tasks[:start]:
                with LOCK:
                    if ACTIVE.get(pair, 0) >= settings.get("parallel_deliveries", 8):
                        break
                    if kind != "send":
                        if (pair, kind) in POLLS or NEXT.get((pair, kind), 0) > monotonic():
                            continue
                        POLLS.add((pair, kind))
                    if kind == "monitor":
                        NEXT[(pair, kind)] = monotonic() + 30
                    ACTIVE[pair] = ACTIVE.get(pair, 0) + 1
                POOL.submit(_work, pair, route, kind, settings)

    def transport(self, target, job, from_queue):
        if not target:
            return nullcontext(None)
        if native_transport.enabled():
            from .native_worker import dispatch
            return dispatch(self.db, target, job, from_queue)
        if not from_queue and job["event_id"]:
            if target["channel"] == "cloudflare":
                return nullcontext("cloudflare")
            if target["channel"] == "aws" and (target["topic_arn"] or target["queue_url"]):
                return nullcontext("aws")
        return nullcontext("https")

    def deliver(self, job, settings, target, transport):
        try:
            if not target:
                outcome = "blocked", None, "unauthorized", 0
            elif transport == "cloudflare":
                outcome = cloudflare.publish(self.db, target, job["body"])
            elif transport == "aws":
                outcome = aws.publish(credentials(self.db, target), target, aws_body(job["body"]))
            else:
                endpoint = target["callback"] if job["request_id"] else target["destination"]
                outcome = webhooks.send(self.db, dict(job, routed_to=endpoint), settings, target.get("rest"))
        except Fault as fault:
            outcome = "blocked", None, fault.code, 0
        except ClientError as error:
            status = error.response["ResponseMetadata"]["HTTPStatusCode"]
            temporary = status >= 500 or status == 429 or error.response["Error"]["Code"].startswith("Throttl")
            outcome = "retry" if temporary else "failed", None, "aws-service", 0
        except BotoCoreError:
            outcome = "retry", None, "aws-network", 0
        return store.finish(self.db, job, settings, outcome)

    def send(self, job, settings, from_queue):
        try:
            target = self.permitted(job)
        except Fault as fault:
            done = store.finish(self.db, job, settings, ("blocked", None, fault.code, 0))
        else:
            done = False
            with self.transport(target, job, from_queue) as transport:
                done = self.deliver(job, settings, target, transport)
        if done:
            publish(job["scope_id"])
        return done

    def consume(self, route, kind, settings):
        queue = route[kind]
        incoming = kind == "inbound_queue_url"
        if route["channel"] == "cloudflare":
            return cloudflare.consume(self.db, route, kind, settings,
                                      lambda body: self.process_queued(route, kind, settings, body))
        clients = credentials(self.db, route)
        for message in aws.receive(clients, queue, incoming, settings["lease_seconds"]):
            if not self.db.running():
                return
            if self.process_queued(route, kind, settings, json.loads(message["Body"])):
                clients.sqs(queue).delete_message(QueueUrl=queue, ReceiptHandle=message["ReceiptHandle"])

    def process_queued(self, route, kind, settings, body):
        pair = route["scope_id"], route["connection_id"]
        queue = route[kind]
        with self.db.sql().cursor() as cur:
            cur.execute("""SELECT scope_id,connection_id,status,channel,queue_url,inbound_queue_url,destination
                FROM ixl_connections WHERE inbound_queue_url=%s OR queue_url=%s""", (queue, queue))
            sources = cur.fetchall()
            if (len(sources) != 1 or sources[0]["status"] != "active" or sources[0]["channel"] != route["channel"]
                    or sources[0][kind] != queue or pair != (sources[0]["scope_id"], sources[0]["connection_id"])
                    or kind == "queue_url" and sources[0]["destination"] != route["destination"]):
                raise Fault(409, "queue-owner")
            if kind == "inbound_queue_url":
                from .inbox import Inbox
                Inbox(self.db).receive_event(*pair, body["event_id"], body)
                return True
            job = store.lease(self.db, route, settings, body)
            if job:
                return self.send(job, settings, True)
            cur.execute("""SELECT body FROM ixl_deliveries WHERE scope_id=%s AND destination_id=%s
                AND delivery_id=%s AND status IN ('accepted','abandoned','failed','blocked','retry')""",
                (*pair, body["delivery_id"]))
            row = cur.fetchone()
            return row and public_event(json.loads(row["body"])) == body


def _work(pair, route, kind, settings):
    from pymysql import MySQLError
    db, delay = None, 0
    try:
        db = Db()
        if not db.running():
            return
        if kind == "monitor":
            clients = credentials(db, route)
            counts = {name: clients.depth(route[name]) for name in ("sns_dlq", "sqs_dlq") if route[name]}
            with LOCK:
                METRICS[pair] = dict(counts, queue_errors=METRICS.get(pair, {}).get("queue_errors", 0))
        elif kind == "send":
            job = store.lease(db, route, settings)
            if job:
                Delivery(db).send(job, settings, False)
        else:
            delay = Delivery(db).consume(route, kind, settings)
    except (Fault, MySQLError, ClientError, BotoCoreError, OSError, TypeError, ValueError, KeyError, AttributeError) as error:
        if route["channel"] == "cloudflare" and kind != "send":
            delay = max(settings.get("retry_seconds", 5), getattr(error, "after", 0))
        with LOCK:
            gauges = METRICS.setdefault(pair, {})
            gauges["queue_errors"] = gauges.get("queue_errors", 0) + 1
    finally:
        with LOCK:
            ACTIVE[pair] -= 1
            if delay:
                NEXT[(pair, kind)] = monotonic() + delay
            POLLS.discard((pair, kind))
        if db:
            db.close()
