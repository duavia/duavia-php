import os
from pathlib import Path


def prepare():
    home = Path(os.environ['DUAVIA_HOME'])
    if home.resolve() != Path('/home/duavia.eu/dev/verification/state'):
        raise RuntimeError('invalid verification state directory')
    package = home / 'duavia_verify.dist-info'
    package.mkdir(mode=0o700, exist_ok=True)
    (package / 'METADATA').write_text('Metadata-Version: 2.1\nName: duavia-verify\nVersion: 1\n')
    (package / 'entry_points.txt').write_text('[duavia.business]\ndvlogic = logic_boot:plugin\n')


def apply(connection, document, mode):
    from duavia.db import Fault
    from duavia.mysql_catalog import execute, rows

    if (document['operation'] != 'update' or document['object_key'] != 'dvcheck'
            or document['scope_id'] != 'default' or document['external_id'] != 'logic'
            or document.get('record_filter') or set(document['data']) != {'label'}
            or set(document['expected']) != {'label'}):
        raise Fault(422, 'invalid verification update')
    local, = document['local_key']
    request = document['request_id']
    value = document['data']['label']
    prior = document['expected']['label']
    before = rows(connection, """SELECT source_id,mode,prior_label,new_label FROM dvlogic_receipts
                       WHERE request_id=%s FOR UPDATE""", request)
    if before:
        if before[0] != dict(source_id=int(local), mode=mode, prior_label=prior, new_label=value):
            raise Fault(409, 'verification receipt mismatch')
        return
    if execute(connection, 'UPDATE dvcheck SET label=%s WHERE id=%s AND label=%s', value, local, prior)[0] != 1:
        raise Fault(409, 'verification precondition')
    execute(connection, """INSERT INTO dvlogic_receipts(request_id,source_id,mode,prior_label,new_label)
            VALUES(%s,%s,%s,%s,%s)""", request, local, mode, prior, value)


def plugin(connection, document):
    apply(connection, document, 'plugin')
