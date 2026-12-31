import json
import os
import sys
from contextlib import closing

from .admin_session import audit
from .db import Db, Fault, HOME
from .mysql_catalog import owns_lock


def require(condition):
    if not condition:
        raise Fault(409, "rotation-incomplete")


class Rotation:
    def __init__(self, current, target):
        self.current, self.target = current, target
        self.key = target.key_id
        current.config = json.loads(self.plain(current.read("config")))
        self.lock = "duavia." + current.config["database"]

    def plain(self, value):
        reader = self.target if value.startswith(self.key + ".") else self.current
        return reader.open(value)

    def acquire(self):
        source = json.loads(self.plain(self.current.read("install-source")))
        with self.current.sql().cursor() as cur:
            if self.current.config.get("legacyMysql"):
                from .mysql_install import source_uuid
                cur.execute("SELECT GET_LOCK(%s,0) AS acquired,%s AS uuid,DATABASE() AS db,CONNECTION_ID() AS session_no",
                            (self.lock, source_uuid(self.current.config)))
            else:
                cur.execute("SELECT GET_LOCK(%s,0) AS acquired,@@server_uuid AS uuid,DATABASE() AS db", (self.lock,))
            row = cur.fetchone()
            self.session_no = row.get("session_no")
            require(row["acquired"] == 1 and source == dict(uuid=row["uuid"], database=row["db"]))

    def owned(self, cur):
        require(self.current.exists("paused"))
        require(owns_lock(cur, self.lock, self.session_no))

    def files(self, write):
        names = {"config", "metadata", "install-source"}
        names.update(p.name for p in HOME.iterdir() if p.name in {"enrollment", "install-step", "openai"}
                     or p.name.startswith(("review-", "plan-")))
        for name in sorted(names, key=lambda n: (n == "config", n)):
            path = HOME / name
            require(path.is_file() and not path.is_symlink())
            source = self.current.read(name)
            value = self.plain(source)
            if write:
                if not source.startswith(self.key + "."):
                    self.target.save(name, self.target.seal(value))
                require(self.target.open(self.target.read(name)) == value)
        if write:
            handle = os.open(HOME, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(handle)
            finally:
                os.close(handle)

    def credentials(self, write):
        last = None
        while True:
            with self.current.tx() as conn, conn.cursor() as cur:
                self.owned(cur)
                query = "SELECT credential_id,material,key_id FROM ixl_credentials"
                if last is not None:
                    query += " WHERE credential_id>%s"
                cur.execute(query + " ORDER BY credential_id LIMIT 100 FOR UPDATE", (last,) if last is not None else ())
                batch = cur.fetchall()
                if not batch:
                    break
                for row in batch:
                    last = row["credential_id"]
                    value = self.plain(row["material"])
                    if write and row["key_id"] == self.key:
                        require(self.target.open(row["material"]) == value)
                    elif write:
                        cur.execute("UPDATE ixl_credentials SET material=%s,key_id=%s WHERE credential_id=%s",
                                    (self.target.seal(value), self.key, last))
                        cur.execute("SELECT material,key_id FROM ixl_credentials WHERE credential_id=%s", (last,))
                        saved = cur.fetchone()
                        require(saved["key_id"] == self.key and self.target.open(saved["material"]) == value)
        from .business_admin import rotate
        rotate(self, write)

    def run(self):
        self.acquire()
        self.files(False)
        self.credentials(False)
        with self.current.tx() as conn, conn.cursor() as cur:
            self.owned(cur)
            cur.execute("DELETE FROM ixl_sessions")
        self.credentials(True)
        with self.current.tx() as conn, conn.cursor() as cur:
            self.owned(cur)
            self.files(True)
            self.owned(cur)
        print(self.key, flush=True)
        require(sys.stdin.buffer.read(1) == b"1")
        with self.current.tx() as conn, conn.cursor() as cur:
            self.owned(cur)
            cur.execute("""SELECT audit_id FROM ixl_audit WHERE scope_id='default'
                           AND operation='rotate-key' AND correlation_id=%s LIMIT 1""", (self.key,))
            if cur.fetchone() is None:
                audit(cur, "default", "cli", "rotate-key", "master", correlation=self.key)


def rotate():
    os.umask(0o077)
    require((HOME / "paused").is_file())
    with closing(Db({})) as current, closing(Db({}, key=sys.stdin.buffer.read(32))) as target:
        Rotation(current, target).run()


if __name__ == "__main__":
    try:
        rotate()
    except Exception:
        raise SystemExit(1) from None
