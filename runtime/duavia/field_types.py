from .shape import require

TEXT = {"char", "varchar", "tinytext", "text", "mediumtext", "longtext"}
INT = {"tinyint": 8, "smallint": 16, "mediumint": 24, "int": 32, "bigint": 64}


def compatible(field, col, previous=None):
    kind, sql = field.get("type"), col["type"]
    error = "incompatible-type-" + field["key"]
    before = previous or {}
    if before.get("source") != field.get("source") or before.get("type") != kind or before.get("mapping"):
        before = {}

    def limit(name, maximum, minimum=0):
        value = field.get(name, before.get(name, maximum))
        require(type(maximum) is int and type(value) is int and minimum <= value <= maximum, error)
        field[name] = value

    if kind == "string":
        require(sql in TEXT, error)
        limit("length", col["length"], 1)
    elif kind == "integer":
        require(sql in INT, error)
        width = INT[sql]
        storage_unsigned = "unsigned" in col["sqlType"].split()
        bits = field.get("bits", before.get("bits", width))
        unsigned = field.get("unsigned", before.get("unsigned", storage_unsigned))
        require(type(bits) is int and bits in INT.values() and type(unsigned) is bool, error)
        if unsigned == storage_unsigned:
            require(bits <= width, error)
        else:
            require(unsigned and bits < width, error)
        field.update(bits=bits, unsigned=unsigned)
    elif kind == "decimal":
        require(sql == "decimal", error)
        scale = col["scale"]
        public = field.get("scale", before.get("scale") if before else scale)
        if scale is None:
            require(public is None, error)
            field.pop("scale", None)
        else:
            require(type(public) is int and public == scale, error)
            field["scale"] = public
        if col["precision"] is None:
            require(field.get("precision", before.get("precision")) is None, error)
            field.pop("precision", None)
        else:
            limit("precision", col["precision"], max(1, min(scale or 0, col["precision"])))
    elif kind == "boolean":
        require(col["sqlType"] == "bit(1)" or col["sqlType"].startswith("tinyint(1)"), error)
    elif kind == "datetime":
        require(sql in ("datetime", "timestamp"), error)
        instant = sql == "timestamp"
        require(field.get("instant", before.get("instant", instant)) is instant, error)
        field["instant"] = instant
        limit("fraction", col["fraction"])
    else:
        require(kind == "date" and sql in ("date", "datetime"), error)
