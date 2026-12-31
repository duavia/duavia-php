import secrets
import uuid
from contextlib import contextmanager, nullcontext

from logic_http import serve
from suite import admin, command, ctx, execute, grant, key, one, partner, rows, sql, status, until


path = 'objects/' + key + '/logic'
procedure = """CREATE PROCEDURE dvlogic_update(IN payload JSON, OUT local_id VARCHAR(160))
SQL SECURITY INVOKER
BEGIN
    DECLARE row_id BIGINT;
    DECLARE rid VARCHAR(96);
    DECLARE old_value VARCHAR(100);
    DECLARE new_value VARCHAR(100);
    SELECT p.source_id,p.request_id,p.previous,p.replacement INTO row_id,rid,old_value,new_value
    FROM JSON_TABLE(payload, '$' COLUMNS(
        source_id BIGINT PATH '$.local_key[0]' ERROR ON EMPTY ERROR ON ERROR,
        request_id VARCHAR(96) PATH '$.request_id' ERROR ON EMPTY ERROR ON ERROR,
        previous VARCHAR(100) PATH '$.expected.label' ERROR ON EMPTY ERROR ON ERROR,
        replacement VARCHAR(100) PATH '$.data.label' ERROR ON EMPTY ERROR ON ERROR,
        object_key VARCHAR(48) PATH '$.object_key',
        op VARCHAR(16) PATH '$.operation',
        external_id VARCHAR(160) PATH '$.external_id',
        scope_id VARCHAR(96) PATH '$.scope_id'
    )) AS p
    WHERE p.object_key='dvcheck' AND p.op='update' AND p.external_id='logic' AND p.scope_id='default';
    UPDATE dvcheck SET label=new_value WHERE id=row_id AND label=old_value;
    IF ROW_COUNT() <> 1 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='verification precondition';
    END IF;
    INSERT INTO dvlogic_receipts(request_id,source_id,mode,prior_label,new_label)
        VALUES(rid,row_id,'procedure',old_value,new_value);
    SET local_id=row_id;
END"""


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def current():
    return partner(path)['label']


def setup():
    if not ctx.get('logic'):
        for operation in ('read', 'create', 'update', 'delete'):
            grant(operation)
        execute(sql, """CREATE TABLE dvlogic_receipts (
            request_id VARCHAR(96) PRIMARY KEY, source_id BIGINT NOT NULL, mode VARCHAR(16) NOT NULL,
            prior_label VARCHAR(100) NOT NULL, new_label VARCHAR(100) NOT NULL
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
        result = command('create', {'label': 'first'}, 'logic')
        check(result['status'] == 'applied' and current() == 'first', 'logic record creation')
        ctx['logic'] = True


def route():
    return next(row for row in admin('businessList')['routes']
                if row['object_key'] == key and row['operation'] == 'update')


@contextmanager
def configured(mode):
    original = route()
    check(original['mode'] == 'sql', 'unexpected initial verification route')
    if mode == 'sql':
        yield
        return
    if mode == 'procedure':
        execute(sql, procedure)
    try:
        resources = serve() if mode == 'rest' else nullcontext(
            {'target': {'procedure': 'dvlogic_update', 'plugin': 'dvlogic'}.get(mode)})
        with resources as options:
            try:
                admin('businessSave', {**original, 'mode': mode, **options})
                selected = route()
                check(selected['mode'] == mode and selected.get('target') == options['target'], 'logic route mismatch')
                yield
            finally:
                selected = route()
                if selected['mode'] != 'sql':
                    admin('businessSave', dict(selected, mode='sql', target=None))
                    check(route()['mode'] == 'sql', 'logic route restoration')
    finally:
        if mode == 'procedure':
            execute(sql, 'DROP PROCEDURE dvlogic_update')


def manual(approve):
    previous = current()
    value = ('approved-' if approve else 'rejected-') + secrets.token_hex(4)
    change = dict(data={'label': value}, expected={'label': previous})
    rid = partner(path, change, 'PATCH', str(uuid.uuid4()), (202,))['request_id']
    identity = dict(request_id=rid)
    until(lambda: rows(sql, """SELECT status FROM ixl_business_reviews
                         WHERE request_id=%s AND status='pending'""", rid))
    try:
        detail = admin('businessList', identity)
        check(detail['current'] == change['expected'] and detail['data'] == change['data'] and
              detail['expected'] == change['expected'] and current() == previous, 'manual request applied too soon')
    except Exception:
        admin('businessReject', identity)
        status(rid)
        raise
    admin('businessApprove' if approve else 'businessReject', identity)
    result = status(rid)
    check(result['status'] == ('applied' if approve else 'rejected'), 'manual decision failed')
    check(current() == (value if approve else previous), 'manual decision result mismatch')


def run(name):
    check(name in ('sql', 'procedure', 'rest', 'plugin', 'approval'), 'unknown logic mode')
    setup()
    if name == 'approval':
        with configured('manual'):
            manual(False)
            manual(True)
        result = command('delete', external='logic', expected={'label': current()})
        check(result['status'] == 'applied', 'logic record deletion')
        partner(path, expect=(404,))
        execute(sql, 'DROP TABLE dvlogic_receipts')
        ctx.pop('logic')
        return
    with configured(name):
        before, value = current(), name + '-' + secrets.token_hex(6)
        result = command('update', {'label': value}, 'logic', {'label': before})
        check(result['status'] == 'applied' and current() == value, 'logic update failed')
        if name != 'sql':
            receipt = one("""SELECT r.mode,r.prior_label,r.new_label,d.label FROM dvlogic_receipts r
                              JOIN dvcheck d ON d.id=r.source_id WHERE r.request_id=%s""", result['request_id'])
            check(receipt == dict(mode=name, prior_label=before, new_label=value, label=value), 'logic receipt mismatch')
