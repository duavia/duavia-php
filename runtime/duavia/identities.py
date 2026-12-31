import json
import re
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from pymysql.err import IntegrityError
from .db import Fault
from .mysql_catalog import rows, execute
from .shape import require


def as_str(value):
    return value.decode("utf-8") if isinstance(value, bytes) else value


def parse_field(f, value):
    error = "invalid-" + f["key"]
    if value is None:
        require(f.get("nullable"), "null-" + f["key"])
        return None
    kind = f["type"]
    if kind == "string":
        require(type(value) is str and len(value) <= f.get("length", 160 if f.get("mapping") else 2**32), error)
    elif kind == "integer":
        bits = f.get("bits", 64)
        low, high = (0, 2**bits) if f.get("unsigned") else (-2**(bits-1), 2**(bits-1))
        require(type(value) is int and low <= value < high, error)
    elif kind == "decimal":
        require(type(value) is str and len(value) <= 68 and re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", value), error)
        number = Decimal(value)
        scale = -number.as_tuple().exponent
        require(f.get("scale", scale) == scale and len(number.as_tuple().digits) <= f.get("precision", 65), error)
        return number
    elif kind == "boolean":
        require(type(value) is bool, error)
    elif kind in ("date", "datetime"):
        try:
            require(type(value) is str, error)
            if kind == "date":
                require(re.fullmatch(r"\d{4}-\d\d-\d\d", value), error)
                return date.fromisoformat(value)
            require(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)", value), error)
            dt = datetime.fromisoformat(value).astimezone(timezone.utc)
            require(dt.microsecond % 10 ** (6-f.get("fraction", 6)) == 0, error)
            return dt.replace(tzinfo=None)
        except (ValueError, OverflowError) as malformed:
            raise Fault(422, error) from malformed
    else:
        raise Fault(422, error)
    return value


class ExternalKeys:
    def __init__(self, db, scope, connection):
        self.db = db
        self.scope = scope
        self.connection = connection

    def find(self, key, field, value, lock=False):
        require(field in ("external_id", "local_key"), "identity-field")
        result = rows(self.db, """
            SELECT external_id,local_key,status FROM ixl_identity_map
            WHERE scope_id=%s AND connection_id=%s AND object_key=%s AND """ + field + "=%s" + (" FOR UPDATE" if lock else ""),
            self.scope, self.connection, key, value)
        return result[0] if result else None

    def local(self, key, external, lock=False, history=False):
        row = self.find(key, "external_id", external, lock)
        if not row or not history and row["status"] != "active":
            raise Fault(404, "not-found")
        return as_str(row["local_key"])

    def external(self, key, local_key, proposed=None, history=False):
        row = self.find(key, "local_key", local_key)
        if not row:
            external = str(uuid.uuid4()) if proposed is None else proposed
            require(type(external) is str and external and len(external) <= 160, "invalid-external-id")
            try:
                execute(self.db, """
                    INSERT INTO ixl_identity_map(scope_id,connection_id,object_key,external_id,local_key,logical_identity)
                    VALUES(%s,%s,%s,%s,%s,MD5(%s))""", self.scope, self.connection, key, external, local_key, local_key)
                return external
            except IntegrityError as error:
                if error.args[0] != 1062:
                    raise
                row = self.find(key, "local_key", local_key, True)
        if not row or not history and row["status"] != "active" or proposed is not None and row["external_id"] != proposed:
            raise Fault(409, "identity-conflict")
        return row["external_id"]

    def project(self, shape, local_key, data, fields, history=False):
        projected = {}
        for key, field in shape.fields.items():
            if field.get("internal") is True or key not in fields or key not in data:
                continue
            value = data[key]
            if value is not None and field.get("mapping"):
                identity = local_key if key == "id" else value
                value = self.external(field["mapping"], identity, history=history)
            projected[key] = value
        return projected
