import ipaddress
import os
import shutil
import re
import subprocess
import threading
from pathlib import Path
import uvicorn
from .db import Db, HOME, MASTER, ROOT


def binary(program):
    paths=os.environ['PATH']+':/usr/sbin:/usr/local/sbin'
    if program=='nginx':
        path=shutil.which(program,path=paths)
        if path:
            return path
    else:
        for folder in dict.fromkeys(paths.split(':')):
            if not folder or not os.access(folder,os.R_OK | os.X_OK):
                continue
            for path in sorted(Path(folder).glob('php*fpm*'),reverse=True):
                if not re.fullmatch(r'php[0-9.]*-fpm[0-9.]*',path.name) or not os.access(path,os.X_OK):
                    continue
                php=subprocess.run([str(path),'-m'],capture_output=True,text=True)
                if php.returncode==0 and {'openssl','pdo_mysql'}<=set(php.stdout.splitlines()):
                    return str(path)
    raise RuntimeError(program)


def start():
    if os.getuid()==0:
        raise RuntimeError('unprivileged-user-required')
    os.umask(0o077)
    web=ROOT/'web'
    db=Db()
    if db.config.get('mysqlCa'):
        db.save('mysql-ca.pem',db.config['mysqlCa'])
    bind=str(ipaddress.IPv4Address(os.getenv('DUAVIA_BIND','127.0.0.1')))
    for name in ('pool.conf','nginx.conf'):
        rendered=(web/name).read_text()
        for key,value in dict(home=HOME,master=MASTER,web=web,bind=bind).items():
            rendered=rendered.replace('@'+key,str(value))
        db.save(name,rendered)
    server=uvicorn.Server(uvicorn.Config('duavia.app:app',uds=str(HOME/'core.sock'),access_log=False,
        proxy_headers=True,forwarded_allow_ips='*',server_header=False,log_level='warning',log_config=None))
    children=[]
    def watch(proc):
        proc.wait()
        server.should_exit=True
    try:
        for args in ([binary('php-fpm'),'-F','-y',str(HOME/'pool.conf')],
                     [binary('nginx'),'-e','stderr','-p',str(HOME)+'/', '-c',str(HOME/'nginx.conf')]):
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
