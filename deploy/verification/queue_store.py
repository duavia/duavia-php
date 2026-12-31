import json
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

root = Path(os.environ["HOME"]) / "verification"
checks = """auth connection permissions api exchange idempotency conflicts export webhook portal sandbox scenarios
history transformations masking schemaImpact reconciliation sql procedure rest plugin approval mysql postgresql
sqlserver oracle sdkPython sdkPhp sdkJs sdkJava sdkCsharp marketplace salesforce hubspot shopify woocommerce sap
examples mcp assistant""".split()


def blank(revision):
    return dict(date=datetime.now(timezone.utc).date().isoformat(), revision=revision, status="queued",
                cleanup="pending", checks=dict.fromkeys(checks, "pending"))


def connect():
    return sqlite3.connect(root / "queue.sqlite", timeout=4)


def install():
    with closing(connect()) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS jobs (
        id INTEGER PRIMARY KEY, run INTEGER NOT NULL, attempt INTEGER NOT NULL, revision TEXT NOT NULL,
        status TEXT NOT NULL, report TEXT NOT NULL, UNIQUE(run,attempt))""")


def enqueue(event):
    run, attempt, revision = (event.get(k) for k in ("run", "attempt", "revision"))
    if not (re.fullmatch("[0-9]{1,18}", run) and re.fullmatch("[0-9]{1,6}", attempt)
            and re.fullmatch("[0-9a-f]{40}", revision)):
        raise ValueError()
    with closing(connect()) as db, db:
        db.execute("""INSERT INTO jobs(run,attempt,revision,status,report) VALUES (?,?,?,'queued',?)
                      ON CONFLICT(run,attempt) DO NOTHING""", (run, attempt, revision, json.dumps(blank(revision))))
        saved, report = db.execute("SELECT revision,report FROM jobs WHERE run=? AND attempt=?", (run, attempt)).fetchone()
        if revision != saved:
            raise ValueError()
        return json.loads(report)


def current():
    with closing(connect()) as db:
        row = db.execute("SELECT report FROM jobs WHERE status<>'queued' ORDER BY run DESC,attempt DESC LIMIT 1").fetchone()
    if not row:
        raise ValueError()
    report = json.loads(row[0])
    report["revision"] = report["revision"][:7]
    return report


def next_job():
    with closing(connect()) as db:
        row = db.execute("""SELECT id,report FROM jobs WHERE status IN ('queued','running')
                            ORDER BY id LIMIT 1""").fetchone()
        return (row[0], json.loads(row[1])) if row else None


def update(job, report):
    with closing(connect()) as db, db:
        db.execute("UPDATE jobs SET status=?,report=? WHERE id=?", (report["status"], json.dumps(report), job))
