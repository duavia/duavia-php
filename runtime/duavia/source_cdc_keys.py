import json
from .db import Fault
from .mysql_catalog import rows
from .source_projection import Projection, identity, scalar
from .shape import require


class Changes:
    def __init__(self, models):
        self.targets = {}
        self.roots = {}
        self.keys = {}
        self.refresh = set()
        for shape in models:
            for table in shape.tables:
                self.targets.setdefault(table, []).append(shape)
            self.roots.setdefault(shape.root, set()).update(shape.local_key)

    def columns(self, table):
        return sorted(self.roots.get(table, ()))

    def record(self, table, values=None):
        for shape in self.targets.get(table, ()):
            if shape.key in self.refresh:
                continue
            if table != shape.root or not values or any(values.get(k) is None for k in shape.local_key):
                self.invalidate(shape)
                continue
            scope = scalar(values[shape.tenant]) if shape.tenant else 'default'
            key = identity([values[k] for k in shape.identity])
            bucket = self.keys.setdefault(shape.key, set())
            bucket.add((scope, key))
            if len(bucket) > 5000:
                self.invalidate(shape)

    def invalidate(self, shape):
        self.refresh.add(shape.key)
        self.keys.pop(shape.key, None)


def affected(db, conn, source, shape, keys, change):
    from .source_sync import batches
    view = Projection(source, shape)
    cols = ([view.tenant] if shape.tenant else []) + view.columns['id']
    match = '(' + ' AND '.join(c + '=%s' for c in cols) + ')'
    for batch in batches(sorted(keys), max(1, min(80, 1500 // len(cols)))):
        if not db.running():
            raise Fault(503, 'paused')
        args = []
        for scope, key in batch:
            if shape.tenant:
                args.append(scope)
            args.extend(json.loads(key))
        items = source.query(view.select + ' WHERE ' + ' OR '.join([match] * len(batch)), *args)
        new = {}
        for row in items:
            scope, data = view.decode(row)
            pair = scope, data['id']
            require(pair in keys and pair not in new, 'source-identity')
            new[pair] = data
        pairs = tuple((scope, key.encode()) for scope, key in batch)
        prior = rows(conn, """SELECT scope_id,local_key,data FROM ixl_source_rows
                      WHERE object_key=%s AND (scope_id,local_key) IN %s FOR UPDATE""", shape.key, pairs)
        old = {(p['scope_id'], p['local_key'].decode()): json.loads(p['data']) for p in prior}
        for pair in batch:
            change(conn, shape, pair[0], old.get(pair), new.get(pair))
