from .shape import require


def rows(db, sql, *args):
    with db.cursor() as cur:
        cur.execute(sql, args or None)
        return list(cur.fetchall())


def execute(db, sql, *args):
    with db.cursor() as cur:
        cur.execute(sql, args or None)
        return cur.rowcount, cur.lastrowid


def owns_lock(cur, name, session_no):
    if getattr(cur.connection, "mysql_version", 80400) < 40100:
        cur.execute("SELECT CONNECTION_ID() AS session_no")
        return cur.fetchone()["session_no"] == session_no
    cur.execute("SELECT IS_USED_LOCK(%s)=CONNECTION_ID() AS owned", (name,))
    return cur.fetchone()["owned"] == 1


class Catalog:
    def __init__(self, db):
        self.db = db
        self.repeatable = rows(db, "SELECT @@transaction_isolation AS isolation_level")[0]["isolation_level"] == "REPEATABLE-READ"
        self.tables = {}
        self.installed = {}
        for r in rows(db, """SELECT TABLE_NAME AS name, ENGINE AS engine FROM information_schema.TABLES
                           WHERE TABLE_SCHEMA=DATABASE() AND TABLE_TYPE='BASE TABLE' ORDER BY TABLE_NAME"""):
            if not r["name"].lower().startswith("ixl_"):
                self.tables[r["name"]] = dict(r, columns=[], indexes=[], foreignKeys=[], triggers=[])
        for table, r in self.metadata("""
            SELECT TABLE_NAME AS tbl,COLUMN_NAME AS name,DATA_TYPE AS type,COLUMN_TYPE AS sqlType,
              IS_NULLABLE AS nullable,CHARACTER_MAXIMUM_LENGTH AS length,NUMERIC_PRECISION AS prec,
              NUMERIC_SCALE AS scale,COLUMN_DEFAULT AS defaultValue,EXTRA AS extra,
              COLLATION_NAME AS collationName,DATETIME_PRECISION AS fraction
            FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE() ORDER BY TABLE_NAME,ORDINAL_POSITION
        """):
            extra = r.pop("extra")
            r.update(nullable=r["nullable"] == "YES", generated=" GENERATED" in extra,
                     autoIncrement="auto_increment" in extra, precision=r.pop("prec"))
            table["columns"].append(r)
        for table, r in self.metadata("""
            SELECT TABLE_NAME AS tbl,INDEX_NAME AS name,NON_UNIQUE AS nonunique,COLUMN_NAME AS col,
                SUB_PART AS prefixLength,IS_VISIBLE AS visibility
            FROM information_schema.STATISTICS WHERE TABLE_SCHEMA=DATABASE() ORDER BY TABLE_NAME,INDEX_NAME,SEQ_IN_INDEX
        """):
            idx = self.group(table["indexes"], r["name"])
            idx["unique"] = not r["nonunique"]
            idx["columns"].append(r["col"])
            if r["prefixLength"] is not None or r["visibility"] != "YES":
                idx["partial"] = True
        for table, r in self.metadata("""
            SELECT k.TABLE_NAME AS tbl,k.CONSTRAINT_NAME AS name,k.COLUMN_NAME AS col,k.REFERENCED_TABLE_NAME AS target,
                k.REFERENCED_COLUMN_NAME AS ref,r.UPDATE_RULE AS onUpdate,r.DELETE_RULE AS onDelete,
                k.REFERENCED_TABLE_SCHEMA=DATABASE() AS localSchema
            FROM information_schema.KEY_COLUMN_USAGE k JOIN information_schema.REFERENTIAL_CONSTRAINTS r
            ON r.CONSTRAINT_SCHEMA=k.CONSTRAINT_SCHEMA AND r.CONSTRAINT_NAME=k.CONSTRAINT_NAME AND r.TABLE_NAME=k.TABLE_NAME
            WHERE k.TABLE_SCHEMA=DATABASE() ORDER BY k.TABLE_NAME,k.CONSTRAINT_NAME,k.ORDINAL_POSITION
        """):
            fk = self.group(table["foreignKeys"], r["name"])
            fk["columns"].append(r.pop("col"))
            fk.setdefault("references", []).append(r.pop("ref"))
            fk.update(r)
            fk["local"] = bool(r["localSchema"])
        for table, r in self.metadata("""
            SELECT EVENT_OBJECT_TABLE AS tbl,TRIGGER_NAME AS name,EVENT_MANIPULATION AS eventName,
                  ACTION_TIMING AS timing,ACTION_ORDER AS sequenceNo,ACTION_STATEMENT AS statementBody
            FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA=DATABASE()
            ORDER BY EVENT_OBJECT_TABLE,ACTION_TIMING,EVENT_MANIPULATION,ACTION_ORDER
        """):
            self.installed[r["name"]] = r.pop("statementBody")
            table["triggers"].append(dict(name=r["name"], timing=r["timing"], event=r["eventName"], position=r["sequenceNo"]))
        for row in rows(db, """SELECT TABLE_NAME AS name,VIEW_DEFINITION AS ddl FROM information_schema.VIEWS
                              WHERE TABLE_SCHEMA=DATABASE() ORDER BY TABLE_NAME"""):
            self.installed[row["name"]] = row["ddl"]

    def metadata(self, query):
        for row in rows(self.db, query):
            table = self.tables.get(row.pop("tbl"))
            if table is not None:
                yield table, row

    @staticmethod
    def group(group, key):
        if not group or group[-1]["name"] != key:
            group.append({"name": key, "columns": []})
        return group[-1]

    def table(self, name):
        table = self.tables.get(name)
        require(table and table["engine"] == "InnoDB", "missing-innodb-" + name)
        return table

    def col(self, table, column):
        result = next((c for c in self.table(table)["columns"] if c["name"] == column), None)
        require(result, f"missing-column-{table}-{column}")
        return result

    def indexed(self, table, cols, unique=False, cover=()):
        all_indexes = self.table(table)["indexes"]
        primary = next((i["columns"] for i in all_indexes if i["name"] == "PRIMARY"), [])
        for i in all_indexes:
            keys = i["columns"]
            if i.get("partial") or keys[:len(cols)] != cols or unique and not (i["unique"] and keys == cols):
                continue
            if set(cover) <= set(keys + primary):
                return True
        return False

    def foreign(self, table, left, target, right):
        return any(f["localSchema"] and f["target"] == target and f["columns"] == left and f["references"] == right
                   for f in self.table(table)["foreignKeys"])

    def privileges(self, shape):
        grants = Grants(self.db)
        check = grants.check
        for table in shape.tables:
            check(table, "SELECT", "TRIGGER")
        for table in ("ixl_src_" + shape.key, "ixl_evt_" + shape.key):
            check(table, "CREATE VIEW", "SHOW VIEW", "DROP")
        check("ixl_objects", "SELECT", "INSERT", "UPDATE")
        check("ixl_dependencies", "INSERT", "DELETE")
        check("ixl_ddl_steps", "SELECT", "INSERT", "UPDATE")
        check("ixl_outbox", "SELECT", "INSERT")
        check("ixl_write_context", "SELECT")


def active_roles(db):
    if getattr(db, "mysql_version", 80400) >= 80019:
        return rows(db, "SELECT ROLE_NAME,ROLE_HOST FROM information_schema.ENABLED_ROLES")
    role_list = rows(db, "SELECT CURRENT_ROLE() AS active_roles")[0]["active_roles"]
    if role_list == "NONE":
        return []
    import re
    roles = []
    token = r"\x60((?:[^\x60]|\x60\x60)*)\x60"
    pattern = re.compile(r"\s*" + token + "@" + token + r"(?:,|$)")
    while role_list:
        match = pattern.match(role_list)
        require(match, "invalid-credentials")
        role, host = (part.replace(chr(96) * 2, chr(96)) for part in match.groups())
        roles.append(dict(ROLE_NAME=role, ROLE_HOST=host))
        role_list = role_list[match.end():]
    return roles


class Grants:
    def __init__(self, db):
        if getattr(db, "mysql_version", 80400) < 80000:
            from .mysql_install import legacy_grants
            self.grants = legacy_grants(db)
            return
        current = rows(db, "SELECT CURRENT_USER() AS account")[0]["account"]
        user, _, host = current.rpartition("@")
        principals = [f"'{user}'@'{host}'"]
        for r in active_roles(db):
            principals.append(f"'{r['ROLE_NAME']}'@'{r['ROLE_HOST']}'")
        self.grants = {}
        for query in (
            "SELECT '*' AS tbl,PRIVILEGE_TYPE FROM information_schema.USER_PRIVILEGES WHERE 1=1",
            "SELECT '*' AS tbl,PRIVILEGE_TYPE FROM information_schema.SCHEMA_PRIVILEGES WHERE TABLE_SCHEMA=DATABASE()",
            "SELECT TABLE_NAME AS tbl,PRIVILEGE_TYPE FROM information_schema.TABLE_PRIVILEGES WHERE TABLE_SCHEMA=DATABASE()"
        ):
            for r in rows(db, query + " AND GRANTEE IN %s", tuple(principals)):
                self.grants.setdefault(r["tbl"], set()).add(r["PRIVILEGE_TYPE"])

    def check(self, table, *permissions):
        effective = self.grants.get("*", set()) | self.grants.get(table, set())
        if "ALL PRIVILEGES" in effective:
            return
        for permission in permissions:
            require(permission in effective, f"grant-{table}-" + permission.lower().replace(" ", "-"))
