import json
from . import source_cdc_oracle, source_cdc_postgres, source_cdc_sqlserver
from .db import Fault
from .events import publish
from .mysql_catalog import execute, rows
from .shape import Shape, require
from .source_cdc_keys import Changes, affected
from .source_db import source_connection


DRIVERS = {'postgresql': source_cdc_postgres, 'sqlserver': source_cdc_sqlserver, 'oracle': source_cdc_oracle}


def pending(conn, key):
    return rows(conn, """SELECT request_id FROM ixl_inbox WHERE object_key=%s
                AND (status='processing' OR (status='pending' AND attempt_no>0)) LIMIT 1""", key)


def advance(db, conn, state, compare, change):
    driver = state['driver']
    require(driver == db.config['source']['driver'], 'cdc-source')
    settings = json.loads(state['settings'])
    models = [Shape(json.loads(r['definition'])) for r in rows(conn, """
        SELECT definition FROM ixl_objects WHERE status='active' ORDER BY object_key""")]
    tracked = set(json.loads(state['tracked']))
    changes = Changes(models)
    if driver == 'postgresql':
        require(set(changes.targets) <= set(settings['tables']), 'cdc-coverage')
    with source_connection(db) as reader:
        position = DRIVERS[driver].consume(reader, settings, state['position_token'], changes)
    refresh = changes.refresh | {shape.key for shape in models if shape.key not in tracked}
    work = [shape for shape in models if shape.key in refresh or shape.key in changes.keys]
    ready = {shape.key for shape in models}
    if work:
        with source_connection(db) as source:
            for shape in work:
                if not db.running():
                    raise Fault(503, 'paused')
                current = rows(conn, """SELECT definition FROM ixl_objects WHERE object_key=%s
                               AND status='active' FOR UPDATE SKIP LOCKED""", shape.key)
                if not current or json.loads(current[0]['definition']) != shape.definition or pending(conn, shape.key):
                    ready.remove(shape.key)
                    continue
                if shape.key in refresh:
                    compare(db, conn, source, shape)
                else:
                    affected(db, conn, source, shape, changes.keys[shape.key], change)
    execute(conn, """UPDATE ixl_source_cdc SET position_token=%s,tracked=%s,problem=NULL WHERE slot=1""",
            position, json.dumps(sorted(ready)))
    return bool(ready != tracked or any(shape.key in ready for shape in work) or state['problem'])


def synchronize_native(db, compare, change):
    if db.config['source']['driver'] not in DRIVERS:
        return False
    state = None
    try:
        with db.tx() as conn:
            current = rows(conn, 'SELECT * FROM ixl_source_cdc WHERE slot=1 FOR UPDATE')
            if not current:
                return False
            state = current[0]
            updated = advance(db, conn, state, compare, change)
    except Fault as fault:
        if state and fault.code != 'paused':
            count, _ = execute(db.sql(), """UPDATE ixl_source_cdc SET problem=%s
                               WHERE slot=1 AND configuration_id=%s""", fault.code[:96], state['configuration_id'])
            if count:
                publish('default')
        raise
    if updated:
        publish()
    return True
