import json
import os
import tempfile
import time

from commerce_api import check
from commerce_contacts import Contact
from suite import db, dev, until


directory = dev / 'private' / 'commerce'


def persist(job):
    directory.mkdir(mode=0o700, exist_ok=True)
    target = directory / job['service']
    with tempfile.NamedTemporaryFile(mode='w', dir=directory, delete=False) as out:
        out.write(db.seal(json.dumps(job)))
        out.flush()
        os.fsync(out.fileno())
    os.replace(out.name, target)
    handle = os.open(directory, os.O_DIRECTORY)
    try:
        os.fsync(handle)
    finally:
        os.close(handle)


def prepare(contact, suffix):
    check(not (directory / contact.name).exists(), 'unresolved commerce cleanup')
    job = dict(service=contact.name, suffix=suffix, origin=contact.origin, ids=[], sent=False)
    persist(job)
    return job


def received(job, rid):
    job['ids'] = [rid]
    persist(job)


def cleanup(contact, job):
    check(contact.origin == job['origin'], 'commerce account changed during cleanup')
    if not job['ids']:
        for delay in (0, 3, 10, 20):
            time.sleep(delay)
            job['ids'] = contact.search()
            if job['ids']:
                persist(job)
                break
        check(job['ids'] or not job['sent'], 'accepted contact identifier unavailable')
    for rid in job['ids']:
        if contact.read(rid) is not None:
            contact.delete(rid)
        until(lambda: contact.removed(rid), 30)
    (directory / job['service']).unlink()


def restore(name):
    path = directory / name
    if path.exists():
        job = json.loads(db.open(path.read_text()))
        check(job['service'] == name, 'invalid commerce journal')
        cleanup(Contact(name, job['suffix']), job)


def recover():
    failures = []
    for name in ('salesforce', 'shopify', 'hubspot', 'woocommerce', 'sap'):
        try:
            restore(name)
        except Exception:
            failures.append(name)
    if failures:
        raise RuntimeError('commerce cleanup incomplete for ' + ', '.join(failures))
