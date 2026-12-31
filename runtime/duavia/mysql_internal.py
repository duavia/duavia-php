from contextlib import contextmanager, closing, nullcontext
from .mysql_session import connect, database_errors
from .source_db import Source


@contextmanager
def internal_source(db, write):
    session = nullcontext(db.dml()) if write else closing(connect(db, db.config["runtime"]))
    with session as conn, database_errors(bool(db.config.get("mysqlDsn"))):
        if not write:
            conn.begin()
        try:
            yield Source(db.config["source"], conn.raw)
        finally:
            if not write:
                conn.rollback()
