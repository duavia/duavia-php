import json
import os
import resource
import subprocess
import sys
import time
from pathlib import Path


def guides():
    from guide_pages import inspect_pages
    from guide_sources import roots

    folders = roots()
    pages, valid, transferred = inspect_pages()
    payload = dict(roots=folders, valid=sorted(valid), pages=[
        {key: page[key] for key in ('lang', 'path', 'id', 'messages')} for page in pages
    ])
    result = subprocess.run(['node', Path(__file__).with_name('guide_mappings.cjs')],
                            env={'PATH': os.environ['PATH']}, input=json.dumps(payload),
                            text=True, capture_output=True, timeout=30, check=True)
    editions = json.loads(result.stdout)
    if editions.keys() != folders.keys() or not all(0 <= v['passed'] <= v['total'] for v in editions.values()):
        raise ValueError('invalid guide counts')
    total = sum(v['total'] for v in editions.values())
    matched = sum(v['passed'] for v in editions.values())
    ok = len(valid) == len(pages) and matched == total and all(v['total'] for v in editions.values())
    return dict(status='passed' if ok else 'failed', articles=len({p['id'] for p in pages}),
                languages=len({p['lang'] for p in pages}), pages=len(pages), passed=len(valid),
                mappings=total, matched=matched, editions=editions), transferred


def openapi():
    from clients_common import credentials, environment, execute
    from suite import api, dev

    count, clients = 100, 4
    request = [sys.executable, dev / 'benchmark.py', api + '/api', '--requests', str(count),
               '--clients', str(clients)]
    outcome = json.loads(execute(request, dev, environment(**credentials()), timeout=90))
    if outcome['requests'] != count or outcome['clients'] != clients or not outcome['bytes']:
        raise ValueError('incomplete OpenAPI benchmark')
    return dict(status='passed', requests=count, passed=count, clients=clients,
                rps=outcome['requests_per_second'], median=outcome['median_ms'],
                p95=outcome['p95_ms']), outcome['bytes']


def cpu_seconds():
    children = resource.getrusage(resource.RUSAGE_CHILDREN)
    return time.process_time() + children.ru_utime + children.ru_stime


def measure(fn):
    start, cpu = time.monotonic(), cpu_seconds()
    result, size = fn()
    print('measurement', fn.__name__, 'seconds', round(time.monotonic() - start, 3),
          'client_cpu_seconds', round(cpu_seconds() - cpu, 3), 'response_bytes', size, flush=True)
    return result
