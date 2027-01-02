import os
import re
from pathlib import Path
from host import BASE, fail, store


def binlog_dir():
    location = BASE / "mysql-binlog-dir"
    if location.exists():
        return location.read_text()
    return ""


def configure_binlog():
    value = os.getenv("DUAVIA_MYSQL_BINLOG_DIR") or binlog_dir()
    if not value:
        return ""
    directory = Path(value).resolve()
    if not directory.is_dir() or directory == Path("/") or not re.fullmatch(r"/[A-Za-z0-9._/-]+", str(directory)):
        fail("missing", "DUAVIA_MYSQL_BINLOG_DIR", issue="local-binlog")
    store(BASE / "mysql-binlog-dir", str(directory))
    return str(directory)


def mount_socket(compose):
    location = BASE / "mysql-socket"
    path = os.getenv("DUAVIA_MYSQL_SOCKET") or (location.read_text() if location.exists() else "")
    if not path:
        return compose
    if not re.fullmatch(r"/[A-Za-z0-9._/-]{1,106}", path) or not Path(path).is_socket():
        fail("missing", "DUAVIA_MYSQL_SOCKET", issue="mysql-connection")
    store(location, path)
    return compose.replace("    volumes:\n", f"    volumes:\n      - {path}:{path}:ro\n", 1)
