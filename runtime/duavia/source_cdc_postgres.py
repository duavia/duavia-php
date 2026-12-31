import re
from .shape import require


def prepare(source, body, tables):
    slot, publication = body.get('slot'), body.get('publication')
    require(all(isinstance(v, str) and re.fullmatch(r'[a-z_][a-z0-9_]{0,62}', v)
                for v in (slot, publication)), 'cdc-name')
    rows = source.query("""SELECT confirmed_flush_lsn::text AS pos,current_schema() AS ns
        FROM pg_replication_slots WHERE slot_name=%s AND plugin='pgoutput' AND database=current_database()
        AND NOT active AND NOT temporary""", slot)
    require(rows and rows[0]['pos'], 'cdc-slot')
    capture = source.query("""SELECT t.tablename AS tbl,to_jsonb(t)->>'rowfilter' AS rule
        FROM pg_publication_tables t JOIN pg_publication p ON p.pubname=t.pubname
        WHERE p.pubname=%s AND t.schemaname=current_schema() AND p.pubinsert AND p.pubupdate
        AND p.pubdelete AND p.pubtruncate""", publication)
    covered = {row['tbl'] for row in capture if not row['rule']}
    require(covered and tables <= covered, 'cdc-coverage')
    return dict(slot=slot, publication=publication, schema=rows[0]['ns'], tables=sorted(covered)), rows[0]['pos']


class Frame:
    def __init__(self, data):
        self.data = bytes(data)
        self.offset = 0

    def take(self, n):
        i = self.offset
        self.offset += n
        require(self.offset <= len(self.data), 'cdc-frame')
        return self.data[i:self.offset]

    def integer(self, size):
        return int.from_bytes(self.take(size), 'big')

    def name(self):
        stop = self.data.find(b'\x00', self.offset)
        require(stop >= 0, 'cdc-frame')
        return self.take(stop - self.offset + 1)[:-1].decode('utf8')

    def relation(self, schema):
        namespace, table = self.name(), self.name()
        self.take(1)
        columns = []
        for _ in range(self.integer(2)):
            self.take(1)
            columns.append((self.name(), self.integer(4)))
            self.take(4)
        return table if namespace == schema else None, columns

    def values(self, columns, selected):
        require(self.integer(2) == len(columns), 'cdc-frame')
        values = {}
        for name, oid in columns:
            tag = self.take(1)
            if tag in (b'n', b'u'):
                continue
            require(tag == b't', 'cdc-frame')
            data = self.take(self.integer(4))
            if name in selected and oid in (20, 21, 23, 25, 1042, 1043, 2950):
                values[name] = data.decode('utf8')
        return values


def consume(source, settings, position, changes):
    slot = settings['slot']
    source.query("SELECT end_lsn FROM pg_replication_slot_advance(%s,%s::pg_lsn)", slot, position)
    end = source.query("SELECT pg_current_wal_flush_lsn()::text AS pos")[0]['pos']
    sql = """SELECT data FROM pg_logical_slot_peek_binary_changes(%s,%s::pg_lsn,4000,
             'proto_version','1','publication_names',%s)"""
    relations, completed, pending = {}, None, False
    for row in source.stream(sql, slot, end, settings['publication']):
        frame = Frame(row['data'])
        kind = frame.take(1)
        if kind == b'B':
            pending = True
        elif kind == b'C':
            frame.take(9)
            finish = frame.integer(8)
            completed = f'{finish >> 32:X}/{finish & 0xFFFFFFFF:X}'
            pending = False
        elif kind == b'R':
            oid = frame.integer(4)
            relations[oid] = frame.relation(settings['schema'])
        elif kind == b'T':
            count = frame.integer(4)
            frame.take(1)
            for _ in range(count):
                table, _ = relations[frame.integer(4)]
                changes.record(table)
        elif kind in (b'I', b'U', b'D'):
            table, columns = relations[frame.integer(4)]
            keys = changes.columns(table)
            marker = frame.take(1)
            if marker in (b'K', b'O'):
                changes.record(table, frame.values(columns, keys))
                if kind == b'D':
                    continue
                marker = frame.take(1)
            require(marker == b'N', 'cdc-frame')
            changes.record(table, frame.values(columns, keys))
        else:
            require(kind in (b'Y', b'O'), 'cdc-frame')
    require(not pending, 'cdc-transaction')
    return completed or end
