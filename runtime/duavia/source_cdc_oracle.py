from .shape import require


def high(source):
    return int(source.query('SELECT DBMS_FLASHBACK.GET_SYSTEM_CHANGE_NUMBER AS scn FROM dual')[0]['scn'])


def prepare(source, body, tables):
    pos = high(source)
    for table in sorted(tables):
        source.query("SELECT VERSIONS_STARTSCN FROM " + source.quote(table)
                     + " VERSIONS BETWEEN SCN %s AND %s WHERE ROWNUM=1", pos, pos)
    return {}, str(pos)


def consume(source, settings, position, changes):
    import oracledb
    try:
        return versions(source, position, changes)
    except oracledb.DatabaseError as error:
        if error.args[0].code in (1466, 1555, 8180, 8181):
            from .db import Fault
            raise Fault(409, 'cdc-retention') from error
        raise


def versions(source, position, changes):
    start, end = int(position), high(source)
    require(start <= end, 'cdc-position')
    if start == end:
        return position
    for table in sorted(changes.targets):
        keys = changes.columns(table)
        selected = ','.join(f'{source.quote(k)} AS k{i}' for i, k in enumerate(keys))
        sql = ("SELECT " + (selected or "VERSIONS_STARTSCN") + " FROM " + source.quote(table)
               + " VERSIONS BETWEEN SCN %s AND %s WHERE (VERSIONS_STARTSCN>%s OR VERSIONS_ENDSCN>%s)")
        if not keys:
            sql += " AND ROWNUM=1"
        for row in source.stream(sql, start, end, start, start):
            changes.record(table, {k: row[f'k{i}'] for i, k in enumerate(keys)})
    return str(end)
