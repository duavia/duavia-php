import os
import re
import stat
import struct
from .db import Fault

NAME = re.compile(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]*\.[0-9]+")
HEADER = struct.Struct("<IBIIIH")
TARGET = re.compile(rb"^(?:INSERT\s+(?:IGNORE\s+)?INTO|REPLACE\s+INTO|UPDATE|DELETE(?:\s+\w+)?\s+FROM)"
                    rb"\s+(?:\x60?\w+\x60?\.)?\x60?(ixl_\w+)\x60?(?=[\s(,]|$)", re.I)
CONTROL = re.compile(rb"^(?:BEGIN|COMMIT|ROLLBACK|SET\s|SAVEPOINT\s|RELEASE\s+SAVEPOINT)", re.I)


def open_log(directory, name, position):
    if not NAME.fullmatch(name) or len(name) > 255:
        raise Fault(422, "mysql-binlog-file")
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, dir_fd=directory)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or not 4 <= position <= info.st_size or os.pread(fd, 4, 0) != b"\xfebin":
                raise Fault(422, "mysql-binlog-file")
            return fd
        except BaseException:
            os.close(fd)
            raise
    except OSError as exc:
        raise Fault(422, "mysql-binlog-file") from exc


def query_changed(payload, version):
    if len(payload) < 11:
        return True
    post = 11 if version < 50000 else 13 + int.from_bytes(payload[11:13], "little")
    sql = payload[post + payload[8] + 1:].lstrip()
    return not (CONTROL.match(sql) or TARGET.match(sql))


def mapped_table(payload, database):
    if len(payload) < 10:
        return None
    index = payload[8] + 10
    if index >= len(payload) or not payload[index] or index + 1 + payload[index] > len(payload):
        return None
    if payload[9:index - 1].decode("utf8", "replace").lower() != database.lower():
        return ""
    return payload[index + 1:index + 1 + payload[index]].decode("utf8", "replace").lower()


def changes(fd, offset, version, database):
    size = os.fstat(fd).st_size
    if size < offset:
        raise Fault(503, "mysql-binlog-file")
    tables = set()
    while offset + HEADER.size <= size:
        data = os.pread(fd, HEADER.size, offset)
        if len(data) != HEADER.size:
            raise Fault(503, "mysql-binlog-file")
        _, kind, _, length, _, _ = HEADER.unpack(data)
        if length < HEADER.size:
            raise Fault(503, "mysql-binlog-file")
        if offset + length > size:
            break
        if kind in (2, 19):
            payload = os.pread(fd, min(length - HEADER.size, 66560), offset + HEADER.size)
            if kind == 2:
                if query_changed(payload, version):
                    tables = None
            else:
                table = mapped_table(payload, database)
                if table is None:
                    tables = None
                elif table and tables is not None and not table.startswith("ixl_"):
                    tables.add(table)
        elif kind in (4, 6, 8, 9, 10, 11, 12, 17, 18) or kind >= 40:
            tables = None
        offset += length
    return offset, tables
