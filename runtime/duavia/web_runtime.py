import os
import re
import subprocess
from pathlib import Path


templates = ("pool.conf", "nginx.conf")


def server_command(paths, web, home):
    return [php_fpm(paths), "-F", "-y", str(home / "pool.conf")]


def php_fpm(paths):
    candidates = []
    missing = set()
    for folder in dict.fromkeys(paths.split(os.pathsep)):
        if not folder or not os.access(folder, os.R_OK | os.X_OK):
            continue
        for path in Path(folder).glob("php*fpm*"):
            if not re.fullmatch(r"php[0-9.]*-fpm[0-9.]*", path.name) or not path.is_file() or not os.access(path, os.X_OK):
                continue
            modules = subprocess.run([str(path), "-m"], capture_output=True, text=True, errors="replace")
            if modules.returncode or not {"openssl", "pdo_mysql", "json"} <= set(modules.stdout.splitlines()):
                continue
            info = subprocess.run([str(path), "-i"], capture_output=True, text=True, errors="replace")
            version = re.search(r"^PHP Version => ([78])\.(\d+)\.(\d+)", info.stdout, re.M)
            driver = re.search(r"^PDO Driver for MySQL => enabled\s+Client API version => (\S+)", info.stdout, re.M | re.I)
            if info.returncode or not version or not driver:
                continue
            php = tuple(map(int, version.groups()))
            client = driver.group(1)
            native = client == "mysqlnd" and php >= (7, 4, 4)
            library = re.match(r"8\.(\d+)\.(\d+)", client)
            if not native and not (library and tuple(map(int, library.groups())) >= (0, 4)):
                missing.add("pdo_mysql · libmysqlclient 8.0.4+ (8.x) / mysqlnd (PHP ≥ 7.4.4)")
                continue
            candidates.append((php, str(path)))
    if not candidates:
        raise RuntimeError(" · ".join(sorted(missing)) or "PHP-FPM 7.x / 8.x · openssl · pdo_mysql · json")
    return max(candidates, key=lambda pair: pair[0])[1]
