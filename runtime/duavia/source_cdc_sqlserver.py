from .shape import require


def high(source):
    value = source.query('SELECT sys.fn_cdc_get_max_lsn() AS pos')[0]['pos']
    require(value and any(value), 'cdc-capture')
    return bytes(value)


def prepare(source, body, tables):
    rows = source.query("""SELECT OBJECT_NAME(source_object_id) AS tbl,capture_instance AS instance
        FROM cdc.change_tables WHERE OBJECT_SCHEMA_NAME(source_object_id)=SCHEMA_NAME()
        AND start_lsn IS NOT NULL AND (has_drop_pending=0 OR has_drop_pending IS NULL)
        ORDER BY start_lsn,capture_instance""")
    instances = {row['tbl']: row['instance'] for row in rows}
    require(instances and tables <= instances.keys(), 'cdc-coverage')
    return dict(instances=instances), high(source).hex()


def consume(source, settings, position, changes):
    end = high(source)
    last = bytes.fromhex(position)
    require(last <= end, 'cdc-position')
    if last == end:
        return position
    start = source.query("SELECT sys.fn_cdc_increment_lsn(%s) AS pos", last)[0]['pos']
    for table in sorted(changes.targets):
        instance = settings['instances'].get(table)
        require(instance, 'cdc-coverage')
        minimum = source.query('SELECT sys.fn_cdc_get_min_lsn(%s) AS pos', instance)[0]['pos']
        require(minimum and any(minimum) and bytes(start) >= bytes(minimum), 'cdc-retention')
        function = 'cdc.[fn_cdc_get_all_changes_' + instance.replace(']', ']]') + ']'
        keys = changes.columns(table)
        selected = ','.join(f'{source.quote(k)} AS k{i}' for i, k in enumerate(keys))
        sql = "SELECT " + (selected or "TOP (1) __$operation") + " FROM " + function + "(%s,%s,'all update old')"
        for row in source.stream(sql, start, end):
            changes.record(table, {k: row[f'k{i}'] for i, k in enumerate(keys)})
    return end.hex()
