import copy
import json
from typing import Protocol
from .access import Access
from .db import Db, Fault, LOCK
from .identities import ExternalKeys
from .mysql_capture import statements
from .mysql_catalog import Catalog, rows
from .mysql_migration import Migration
from .mysql_reads import Reads
from .object_writes import Writes
from .shape import Shape
from .shape_checks import validate


class DatabaseAdapter(Protocol):
    def discover(self) -> dict: ...
    def plan(self, definition: dict) -> dict: ...
    def apply(self, definition: dict) -> None: ...
    def uninstall(self) -> None: ...
    def page(self, definition, scope, connection, op, fields, filters, sort, after, limit, export) -> dict: ...
    def one(self, definition, scope, connection, external_id, fields) -> dict: ...
    def project(self, definition, scope, connection, local_key, data, fields) -> dict: ...
    def write(self, definition, scope, connection, op, external_id, data, expected, root_event, correlation, request_id) -> str: ...


class Engine(DatabaseAdapter):
    def __init__(self, db: Db, access: Access):
        self.db = db
        self.access = access

    def discover(self):
        catalog = Catalog(self.db.install())
        return {"tables": list(catalog.tables.values()), "dialect": "mysql", "repeatableRead": catalog.repeatable}

    def _compile(self, definition):
        catalog = Catalog(self.db.install())
        shape = Shape(copy.deepcopy(definition))
        validate(shape, catalog)
        migration = Migration(catalog, shape.key, statements(shape))
        review = dict(ddl=[sql for _, _, sql in migration.changes], contract=shape.definition,
                      schema=[catalog.table(t) for t in shape.tables])
        return shape, migration, json.dumps(review, sort_keys=True, default=str)

    def plan(self, definition):
        with LOCK:
            shape, migration, review = self._compile(definition)
            preview = migration.preview(shape)
            self.db.save("plan-" + shape.key, self.db.seal(review))
            return preview

    def apply(self, definition):
        with LOCK:
            if not self.db.exclusive():
                raise Fault(503, "not-exclusive")
            shape, migration, review = self._compile(definition)
            token = "plan-" + shape.key
            if not self.db.exists(token) or self.db.open(self.db.read(token)) != review:
                raise Fault(409, "review-required")
            self.db.remove(token)
            migration.apply(shape)

    def uninstall(self):
        with LOCK:
            if not self.db.exclusive():
                raise Fault(503, "not-exclusive")
            db = self.db.install()
            catalog = Catalog(db)
            for record in rows(db, "SELECT object_key FROM ixl_objects ORDER BY object_key"):
                Migration(catalog, record["object_key"], {}).apply()

    def page(self, definition, scope, connection, op, fields, filters, sort, after, limit, export=False):
        keys = ExternalKeys(self.db.sql(), scope, connection)
        return Reads(Shape(definition), keys).page(op, fields, filters, sort, after, limit, export)

    def local(self, definition, scope, connection, local_key):
        keys = ExternalKeys(self.db.sql(), scope, connection)
        return Reads(Shape(definition), keys).one(local_key, lock=True)

    def one(self, definition, scope, connection, external_id, fields):
        shape = Shape(definition)
        keys = ExternalKeys(self.db.sql(), scope, connection)
        local = keys.local(shape.key, external_id)
        rule = self.access.filter(scope, connection, shape.key, "inbound", "read")
        item = Reads(shape, keys).one(local, rule)
        return keys.project(shape, local, item, fields)

    def project(self, definition, scope, connection, local_key, data, fields):
        keys = ExternalKeys(self.db.sql(), scope, connection)
        return keys.project(Shape(definition), local_key, data, fields, history=True)

    def write(self, definition, scope, connection, op, external_id, data, expected, root_event, correlation, request_id):
        keys = ExternalKeys(self.db.dml(), scope, connection)
        return Writes(Shape(definition), keys, self.access).apply(
            op, external_id, data or {}, expected or {}, root_event, correlation, request_id)
