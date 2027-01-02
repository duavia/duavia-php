import fcntl
import os
import shutil
import subprocess
import sys
from pathlib import Path

from queue_store import next_job, root, update
import sync

work = root / 'work'
code = work / 'deploy/verification'


def checkout(revision):
    if work.resolve() != work or work.is_symlink():
        raise ValueError('invalid checkout')
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(mode=0o700)
    sync.run(work, 'git', 'init', '--quiet', '-b', 'main')
    sync.run(work, 'git', 'remote', 'add', 'origin', sync.REPO)
    paths = '/deploy/verification/\n/duavia\n/deploy/native/help.sh\n/deploy/cli/messages.py\n/deploy/cli/troubleshooting.py\n' + sync.CHECKOUT
    sync.run(work, 'git', 'sparse-checkout', 'set', '--no-cone', '--stdin', stdin=paths)
    sync.run(work, 'git', 'fetch', '--depth=1', '--filter=blob:none', '--no-tags', 'origin', revision)
    sync.run(work, 'git', 'checkout', '-B', 'main', 'FETCH_HEAD')
    if sync.run(work, 'git', 'rev-parse', 'HEAD', output=True) != revision:
        raise RuntimeError('invalid revision')
    with (sync.BASE / '.sync.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        sync.build(work)


def environment():
    paths = (code, root/'state', work/'runtime', work/'dependencies', root.parent)
    return dict(os.environ, PYTHONPATH=os.pathsep.join(map(str, paths)), DUAVIA_BIND='127.0.0.3',
                DUAVIA_HOME=str(root/'state'), DUAVIA_MASTER=str(root.parent/'master'),
                DUAVIA_TRUSTED_PROXIES='127.0.0.1')


def run():
    queued = next_job()
    if not queued:
        return
    job, report = queued
    revision = report['revision']
    print('verification', job, revision, flush=True)
    try:
        if report['status'] == 'running':
            subprocess.run([sys.executable, '-B', code/'runner.py', str(job), revision, 'recover'],
                           env=environment(), check=True)
            return
        report['status'] = 'running'
        update(job, report)
        checkout(revision)
        result = subprocess.run([sys.executable, '-B', code/'runner.py', str(job), revision],
                                env=environment())
        if result.returncode:
            print('verification process exit', result.returncode, flush=True)
    except Exception as exc:
        print('verification error', type(exc).__name__, flush=True)
        report.update(status='failed', cleanup='failed')
        update(job, report)


if __name__ == '__main__':
    os.umask(0o077)
    os.environ.update(GIT_TERMINAL_PROMPT='0', npm_config_cache=str(sync.CACHE/'npm'),
                      COMPOSER_HOME=str(sync.BASE/'.composer'), COMPOSER_CACHE_DIR=str(sync.CACHE/'composer'),
                      PIP_CACHE_DIR=str(sync.CACHE/'pip'))
    with (root / 'running.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        run()
