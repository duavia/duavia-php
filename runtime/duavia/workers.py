import time
import shutil
import logging
from threading import Event, Thread
from contextlib import closing
from .capture import Capture
from .db import Db, HOME, Fault
from .delivery import Delivery
from .events import publish
from .jobs import process,export_batch
from .mysql_catalog import owns_lock
from .source_sync import synchronize
from .worker_signals import OUTBOX, DISPATCH, SOURCE
from .reconciliation import process as reconcile_batch


class Workers:
    def __init__(self):
        self.end=Event()
        self.threads=[]

    def start(self):
        for function in (self.leader,self.capture,self.receive,self.dispatch,self.export,self.source,self.reconciliation):
            task=Thread(target=function,daemon=True,name=function.__name__)
            self.threads.append(task)
            task.start()

    def stop(self):
        self.end.set()
        Db().update_status(exclusive=False)
        for task in self.threads[1:]:
            task.join(35)
        self.threads[0].join(6)

    def leader(self):
        while not self.end.is_set():
            with closing(Db()) as db:
                if db.ready():
                    try:
                        with db.sql().cursor() as cur:
                            name='duavia.'+db.config['database']
                            cur.execute('SELECT GET_LOCK(%s,0) AS acquired,CONNECTION_ID() AS session_no',(name,))
                            lock=cur.fetchone()
                            if lock['acquired']:
                                db.update_status(exclusive=True,mysql=True)
                                if db.exists('reconcile'):
                                    db.update_status(cdc='reconciliation_required')
                                previous = None
                                while not self.end.is_set():
                                    if not owns_lock(cur,name,lock['session_no']):
                                        raise Fault(503,'lock-lost')
                                    total,used,_=shutil.disk_usage(HOME)
                                    disk='critical' if used/total>=.9 else 'warning' if used/total>=.8 else 'ok'
                                    db.update_status(disk=disk)
                                    status = db.write_health()
                                    current = status['paused'], status['cdc']
                                    if previous is not None and current != previous:
                                        publish()
                                    previous = current
                                    self.end.wait(3)
                                for thread in self.threads[1:]:
                                    thread.join(35)
                            else:
                                db.update_status(mysql=True)
                    except Exception as error:
                        db.update_status(mysql=False)
                        logging.error('Coordination %s',type(error).__name__)
                    finally:
                        db.update_status(exclusive=False)
            self.end.wait(3)

    def cycle(self,action,delay,signal=None):
        deadline = 0
        while not self.end.is_set():
            hints = signal.wait(self.end, deadline-time.monotonic()) if signal else set()
            if self.end.is_set():
                return
            due = deadline <= time.monotonic() or None in hints
            try:
                with closing(Db()) as db:
                    if db.running() and db.ready() and not db.exists('reconcile'):
                        if signal is DISPATCH and hints and None not in hints:
                            Delivery(db).dispatch(hints)
                        if due or signal is not DISPATCH:
                            action(db)
            except Exception as error:
                logging.error('%s %s',action.__name__,type(error).__name__)
                self.end.wait(3)
            if signal is None:
                self.end.wait(delay)
            elif due:
                deadline = time.monotonic() + delay

    def receive(self):
        from .binlog import connector
        if connector() != "python":
            from .native_worker import inbox
            return self.cycle(inbox,.25)
        def drain(db):
            for _ in range(50):
                if not db.running() or not process(db):
                    return
        self.cycle(drain,.25)

    def capture(self):
        self.cycle(lambda db:Capture(db).run(),1,OUTBOX)

    def dispatch(self):
        last=0
        def tick(db):
            nonlocal last
            service=Delivery(db)
            service.dispatch()
            if time.monotonic()-last>60:
                last=time.monotonic()
                service.expire()
        self.cycle(tick,.5,DISPATCH)

    def export(self):
        self.cycle(export_batch,1)

    def source(self):
        from .mysql_watch import required, monitor
        delay = 0
        while not self.end.is_set():
            SOURCE.wait(self.end, delay)
            if self.end.is_set():
                return
            try:
                with closing(Db()) as db:
                    if not db.ready() or not db.running() or db.exists("reconcile"):
                        delay = None
                    elif required(db):
                        monitor(db, self.end)
                        delay = 0
                    else:
                        synchronize(db)
                        delay = 5
            except Exception as error:
                logging.error("Source %s", error.code if isinstance(error, Fault) else type(error).__name__)
                self.end.wait(3)
                delay = 0

    def reconciliation(self):
        self.cycle(reconcile_batch,1)
