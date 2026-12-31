import ipaddress
import os
import shutil
import subprocess
import threading
from pathlib import Path
from .worker_socket import WorkServer
from .db import Db, HOME, MASTER, ROOT
from .web_runtime import server_command, templates
from . import binlog


def start():
    if os.getuid()==0:
        raise RuntimeError('unprivileged-user-required')
    os.umask(0o077)
    web=ROOT/'web'
    paths=os.environ['PATH']+':/usr/sbin:/usr/local/sbin'
    backend=server_command(paths, web, HOME)
    connector=binlog.connector()
    if connector != 'python':
        binlog.executable(connector)
    nginx=shutil.which('nginx',path=paths)
    if not nginx:
        raise RuntimeError('nginx')
    db=Db()
    db.update_status(connector=connector)
    db.save('mysql-verify.cnf','[client]\nprotocol=TCP\nssl-mode=VERIFY_IDENTITY\n')
    if db.config.get('mysqlCa'):
        db.save('mysql-ca.pem',db.config['mysqlCa'])
    bind=str(ipaddress.IPv4Address(os.getenv('DUAVIA_BIND','127.0.0.1')))
    for name in templates:
        rendered=(web/name).read_text()
        for key,value in dict(home=HOME,master=MASTER,web=web,static=ROOT/'static',bind=bind).items():
            rendered=rendered.replace('@'+key,str(value))
        db.save(name,rendered)
    server=WorkServer()
    children=[]
    def watch(proc):
        proc.wait()
        server.should_exit=True
    try:
        for args in (backend,
                     [nginx,'-e','stderr','-p',str(HOME)+'/', '-c',str(HOME/'nginx.conf')]):
            child=subprocess.Popen(args,cwd=HOME)
            children.append(child)
            threading.Thread(target=watch,args=(child,),daemon=True).start()
        server.run()
        if any(c.poll() not in (None,0) for c in children):
            raise SystemExit(1)
    finally:
        for c in reversed(children):
            if c.poll() is None:
                c.terminate()
                try:
                    c.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    c.kill()
                    c.wait()


if __name__=='__main__':
    start()
