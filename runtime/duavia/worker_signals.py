from contextlib import contextmanager, suppress
import os
from threading import Condition


class Signal:
    def __init__(self):
        self.condition = Condition()
        self.pending = set()
        self.pipe = None

    @contextmanager
    def channel(self):
        reader, writer = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            with self.condition:
                self.pipe = writer
                if self.pending:
                    os.write(writer, b"\0")
            yield reader
        finally:
            with self.condition:
                self.pipe = None
            os.close(writer)
            os.close(reader)

    def after_commit(self, conn, key=None):
        conn.commit_signals.setdefault(self, set()).add(key)

    def send(self, keys=(None,)):
        with self.condition:
            self.pending.update(keys)
            if self.pipe is not None:
                with suppress(BlockingIOError):
                    os.write(self.pipe, b"\0")
            self.condition.notify_all()

    def wait(self, stop, timeout):
        with self.condition:
            self.condition.wait_for(lambda: self.pending or stop.is_set(), timeout)
            pending, self.pending = self.pending, set()
            return pending


OUTBOX = Signal()
DISPATCH = Signal()
SOURCE = Signal()


def wake():
    for signal in (OUTBOX, DISPATCH, SOURCE):
        signal.send()
