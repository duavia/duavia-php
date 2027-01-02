import copy
import json
from typing import Protocol
from .access import Access
from .db import Db, Fault, LOCK
from .identities import ExternalKeys
from .mysql_capture import statements, event_view
from .mysql_catalog import Catalog, rows
from .mysql_migration import Migration
from .mysql_reads import Reads
from .object_writes import Writes
from .shape import Shape
from .shape_checks import validate
from .source_db import source_connection
from .source_reads import SourceReads
from .source_plan import ExternalCatalog
from .source_sync import initialize_rows, write_source


class DatabaseAdapter(Protocol):
    def discover(self, *, installing=False) -> dict: ...
    def plan(self, definition: dict, resolve_filter=None) -> dict: ...
    def apply(self, definition: dict, activation=None, resolve_filter=None) -> None: ...
    def uninstall(self) -> None: ...
    def page(self, definition, scope, connection, op, fields, filters, sort, after, limit, export) -> dict: ...
    def one(self, definition, scope, connection, external_id, fields) -> dict: ...
    def project(self, definition, scope, connection, local_key, data, fields) -> dict: ...
    def write(self, definition, scope, connection, op, external_id, data, expected, root_event, correlation, request_id) -> str: ...


class Engine(DatabaseAdapter):
    def __init__(self, db: Db, access: Access):
        self.db = db
        self.access = access
        self.external = "source" in db.config

    def catalog(self, *, installing=False):
        return ExternalCatalog(self.db, installing=installing) if self.external else Catalog(self.db.install())

    def discover(self, *, installing=False):
        catalog = self.catalog(installing=installing)
        return {"tables": list(catalog.tables.values()), "dialect": catalog.dialect if self.external else "mysql",
                "repeatableRead": catalog.repeatable}

    def _compile(self, definition, resolve_filter):
        catalog = self.catalog()
        shape = Shape(copy.deepcopy(definition))
        validate(shape, catalog)
        desired = {} if self.db.config.get("legacyMysql") else (
            event_view(shape) if self.external else statements(shape, self.db.config.get("mysqlVersion", 80400)))
        migration = Migration(catalog, shape.key, desired)
        review = dict(ddl=[sql for _, _, sql in migration.changes], contract=shape.definition,
                      schema=[catalog.table(t) for t in shape.tables])
        rule = resolve_filter(shape, catalog) if resolve_filter else None
        if rule is not None:
            review["record_filter"] = rule
        return shape, migration, json.dumps(review, sort_keys=True, default=str), rule

    def plan(self, definition, resolve_filter=None):
        with LOCK:
            shape, migration, review, rule = self._compile(definition, resolve_filter)
            preview = migration.preview(shape, self.external)
            if rule is not None:
                preview["record_filter"] = rule
            self.db.save("plan-" + shape.key, self.db.seal(review))
            return preview

    def apply(self, definition, activation=None, resolve_filter=None):
        with LOCK:
            if not self.db.exclusive():
                raise Fault(503, "not-exclusive")
            shape, migration, review, _ = self._compile(definition, resolve_filter)
            token = "plan-" + shape.key
            if not self.db.exists(token) or self.db.open(self.db.read(token)) != review:
                raise Fault(409, "review-required")
            self.db.remove(token)
            if self.external:
                with source_connection(self.db) as source:
                    migration.apply(shape, lambda conn, model: initialize_rows(conn, source, model), activation)
            else:
                migration.apply(shape, activation=activation)

    def uninstall(self):
        with LOCK:
            if not self.db.exclusive():
                raise Fault(503, "not-exclusive")
            db = self.db.install()
            catalog = self.catalog()
            for record in rows(db, "SELECT object_key FROM ixl_objects ORDER BY object_key"):
                Migration(catalog, record["object_key"], {}).apply()

    def page(self, definition, scope, connection, op, fields, filters, sort, after, limit, export=False):
        keys = ExternalKeys(self.db.sql(), scope, connection)
        key = definition["key"]
        if sort and (not isinstance(sort, list) or any(
                not isinstance(r, dict) or not isinstance(r.get("field"), str)
                or r["field"] in self.access.masks(scope, connection, key) for r in sort)):
            raise Fault(422, "sort-denied")
        if self.external:
            with source_connection(self.db) as source:
                result = SourceReads(source, Shape(definition), keys).page(op, fields, filters, sort, after, limit, export)
        else:
            result = Reads(Shape(definition), keys).page(op, fields, filters, sort, after, limit, export)
        if not export:
            result["items"] = [self.access.mask(scope, connection, key, item) for item in result["items"]]
        return result

    def local(self, definition, scope, connection, local_key):
        keys = ExternalKeys(self.db.sql(), scope, connection)
        if self.external:
            with source_connection(self.db) as source:
                return SourceReads(source, Shape(definition), keys).one(local_key)
        return Reads(Shape(definition), keys).one(local_key, lock=True)

    def one(self, definition, scope, connection, external_id, fields):
        shape = Shape(definition)
        keys = ExternalKeys(self.db.sql(), scope, connection)
        local = keys.local(shape.key, external_id)
        rule = self.access.read_filter(scope, connection, definition)
        if self.external:
            with source_connection(self.db) as source:
                item = SourceReads(source, shape, keys).one(local, rule)
        else:
            item = Reads(shape, keys).one(local, rule)
        return self.access.mask(scope, connection, shape.key, keys.project(shape, local, item, fields))

    def project(self, definition, scope, connection, local_key, data, fields):
        keys = ExternalKeys(self.db.sql(), scope, connection)
        projected = keys.project(Shape(definition), local_key, data, fields, history=True)
        return self.access.mask(scope, connection, definition["key"], projected)

    def write(self, definition, scope, connection, op, external_id, data, expected, root_event, correlation, request_id):
        keys = ExternalKeys(self.db.dml(), scope, connection)
        if self.external:
            return write_source(self.db, self.access, Shape(definition), keys, op, external_id, data, expected,
                                root_event, correlation, request_id)
        return Writes(Shape(definition), keys, self.access).apply(
            op, external_id, data or {}, expected or {}, root_event, correlation, request_id)
