import json
from uuid import uuid4
from .db import Fault
from .shape import Shape, require
from .source_cdc import DRIVERS
from .source_db import source_connection


def status(cur, driver):
    cur.execute("SELECT * FROM ixl_source_cdc WHERE slot=1")
    row = cur.fetchone()
    info = dict(driver=driver, supported=driver in DRIVERS, enabled=bool(row))
    if row:
        settings = json.loads(row['settings'])
        info.update(configuration_id=row['configuration_id'], position=row['position_token'],
                    problem=row['problem'], updated=str(row['updated_at']), tracked=json.loads(row['tracked']),
                    slot=settings.get('slot'), publication=settings.get('publication'))
    return info


def action(cur, db, user, action, body):
    user.require('Admin', True)
    driver = db.config.get('source', {}).get('driver')
    if action == 'nativeCdcStatus':
        return status(cur, driver)
    require(action == 'nativeCdcSave' and driver in DRIVERS and type(body.get('enabled')) is bool, 'cdc-source')
    cur.execute("SELECT configuration_id FROM ixl_source_cdc WHERE slot=1 FOR UPDATE")
    current = cur.fetchone()
    if (current and current['configuration_id']) != body.get('configuration_id'):
        raise Fault(409, 'cdc-changed')
    if not body['enabled']:
        cur.execute("DELETE FROM ixl_source_cdc WHERE slot=1")
        return status(cur, driver)
    cur.execute("SELECT definition FROM ixl_objects WHERE status='active' ORDER BY object_key FOR UPDATE")
    tables = {t for r in cur.fetchall() for t in Shape(json.loads(r['definition'])).tables}
    with source_connection(db) as source:
        settings, position = DRIVERS[driver].prepare(source, body, tables)
    cur.execute("""INSERT INTO ixl_source_cdc(slot,configuration_id,driver,settings,position_token,tracked)
                   VALUES(1,%s,%s,%s,%s,'[]') AS next_config
                   ON DUPLICATE KEY UPDATE configuration_id=next_config.configuration_id,driver=next_config.driver,
                   settings=next_config.settings,position_token=next_config.position_token,tracked='[]',problem=NULL""",
                (uuid4().hex, driver, json.dumps(settings), position))
    return status(cur, driver)
