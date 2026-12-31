from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from time import monotonic
from .worker_signals import DISPATCH


POOL = ThreadPoolExecutor(max_workers=32, thread_name_prefix="ixl-send")
LOCK = Lock()
ACTIVE, METRICS, POLLS, NEXT, WAITING = {}, {}, set(), {}, set()


def schedule(pair, route, settings, work, urgent):
    tasks = ["send"]
    if not urgent and route["channel"] in ("aws", "cloudflare"):
        if route["queue_url"] and route["destination"]:
            tasks.append("queue_url")
        if route["inbound_queue_url"]:
            tasks.append("inbound_queue_url")
        if route["channel"] == "aws" and NEXT.get((pair, "monitor"), 0) <= monotonic():
            tasks.append("monitor")
    start = NEXT.get(pair, 0) % len(tasks)
    if not urgent:
        NEXT[pair] = start + 1
    for kind in tasks[start:] + tasks[:start]:
        with LOCK:
            if ACTIVE.get(pair, 0) >= settings.get("parallel_deliveries", 8):
                if urgent:
                    WAITING.add(pair)
                break
            if kind != "send":
                if (pair, kind) in POLLS or NEXT.get((pair, kind), 0) > monotonic():
                    continue
                POLLS.add((pair, kind))
            if kind == "monitor":
                NEXT[(pair, kind)] = monotonic() + 30
            ACTIVE[pair] = ACTIVE.get(pair, 0) + 1
        POOL.submit(work, pair, route, kind, settings)


def complete(pair, kind, delay, sent):
    with LOCK:
        ACTIVE[pair] -= 1
        if delay:
            NEXT[(pair, kind)] = monotonic() + delay
        POLLS.discard((pair, kind))
        waiting = pair in WAITING
        WAITING.discard(pair)
    if sent or waiting:
        DISPATCH.send((pair,))
