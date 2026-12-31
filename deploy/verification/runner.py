import importlib
import signal
import sys
import traceback
from contextlib import ExitStack
from pathlib import Path

from queue_store import checks, next_job, update
import instance


def error(label, exc):
    frames = traceback.extract_tb(exc.__traceback__)
    trace = ' '.join(f'{Path(f.filename).name}:{f.lineno}' for f in frames[-5:])
    detail = getattr(exc, 'code', '')
    if isinstance(exc, RuntimeError) and len(exc.args) == 3 and isinstance(exc.args[1], int):
        detail = exc.args[1:]
    print(label, type(exc).__name__, detail, trace, flush=True)


def timed_out(*_):
    raise TimeoutError('check deadline')


class Verification:
    def __init__(self, job, report):
        self.job = job
        self.report = report
        self.results = report['checks']
        self.process = None
        self.listener = None
        self.visited = set()

    def check(self, name, fn, *args):
        import suite
        if name in self.visited or name not in checks:
            raise ValueError(name)
        self.visited.add(name)
        print('start', name, flush=True)
        signal.alarm(360)
        try:
            fn(*args)
            self.results[name] = 'passed'
        except suite.Unavailable:
            self.results[name] = 'excluded'
        except Exception as exc:
            self.results[name] = 'failed'
            error(name, exc)
        finally:
            signal.alarm(0)
        print('result', name, self.results[name], flush=True)
        update(self.job, self.report)

    def group(self, module, names):
        def execute(name):
            importlib.import_module(module).run(name)
        for name in names.split():
            self.check(name, execute, name)

    def run(self):
        instance.reset(create=True)
        self.process = instance.start()
        instance.wait_ready(self.process)
        import suite
        import receiver
        import commerce
        commerce.recover()
        self.listener = receiver.start()
        self.check('auth', suite.signin)
        self.check('connection', suite.connect)
        import features
        for name, fn in features.cases.items():
            self.check(name, fn)
        self.group('logic', 'sql procedure rest plugin approval')
        self.group('clients', 'sdkPython sdkPhp sdkJs sdkJava sdkCsharp examples mcp assistant')
        self.group('commerce', 'salesforce hubspot shopify woocommerce sap')
        self.group('native', 'postgresql sqlserver oracle')
        assert self.visited == set(checks)

    def cleanup(self):
        with ExitStack() as final:
            final.callback(instance.reset)
            if 'suite' in sys.modules and hasattr(sys.modules['suite'], 'db'):
                final.callback(sys.modules['suite'].db.close)
            if 'commerce' in sys.modules:
                final.callback(sys.modules['commerce'].recover)
            if 'native' in sys.modules:
                final.callback(sys.modules['native'].recover)
            instance.stop(self.process)
            if self.listener:
                self.listener.shutdown()
                self.listener.server_close()


def main():
    if not __debug__:
        raise RuntimeError('assertions required')
    signal.signal(signal.SIGALRM, timed_out)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    job, report = next_job()
    assert job == int(sys.argv[1]) and report['revision'] == sys.argv[2]
    verify = Verification(job, report)
    try:
        if sys.argv[3:] == ['recover']:
            if (instance.state / 'config').exists():
                import commerce
                import native
        else:
            verify.run()
    except Exception as exc:
        error('run', exc)
    finally:
        try:
            verify.cleanup()
            report['cleanup'] = 'passed'
        except Exception as exc:
            error('cleanup', exc)
            report['cleanup'] = 'failed'
        success = report['cleanup'] == 'passed' and all(v in ('passed','excluded') for v in verify.results.values())
        report['status'] = 'complete' if success else 'failed'
        update(job, report)


if __name__ == '__main__':
    main()
