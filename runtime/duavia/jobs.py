import json
import pymysql
from .access import Access
from .db import Fault
from .delivery import Delivery
from .engine import Engine
from .events import publish
from .inbox import Inbox, identifier
from .mysql_catalog import rows, execute
from .worker_signals import SOURCE


def reserve(db):
    with db.tx() as conn:
        work=rows(conn,"""SELECT i.request_id,i.scope_id FROM ixl_inbox i JOIN ixl_objects o USING(object_key)
            WHERE o.status='active' AND i.operation<>'export' AND
            ((i.status='pending' AND i.next_attempt_at<=UTC_TIMESTAMP(6))
             OR (i.status='processing' AND i.lease_until<=UTC_TIMESTAMP(6)))
            ORDER BY i.next_attempt_at,i.request_id LIMIT 1 FOR UPDATE SKIP LOCKED""")
        if not work:
            return None
        lease=identifier()
        task=work[0]
        execute(conn,"""UPDATE ixl_inbox SET lease_id=%s,lease_until=UTC_TIMESTAMP(6)+INTERVAL 90 SECOND,
            status='processing',attempt_no=attempt_no+1 WHERE request_id=%s""",lease,task['request_id'])
        return task['scope_id'],task['request_id'],lease


def finish(db,conn,row,result,dml=True):
    execute(conn,"""UPDATE ixl_inbox SET status=%s,result=%s,lease_until=NULL,lease_id=NULL
        WHERE request_id=%s""",result['status'],json.dumps(result),row['request_id'])
    Delivery(db).callback(row['scope_id'],row['connection_id'],row['request_id'],result,dml=dml)
    if db.config.get("source", {}).get("binlogFile") and "operation" in row:
        SOURCE.after_commit(conn, "resume")


def process(db):
    task=reserve(db)
    if not task:
        return False
    scope,rid,lease=task
    query="""SELECT * FROM ixl_inbox WHERE request_id=%s AND scope_id=%s AND status='processing'
        AND lease_id=%s AND lease_until>UTC_TIMESTAMP(6) FOR UPDATE"""
    try:
        with db.tx_dml() as conn:
            locked=rows(conn,query,rid,scope,lease)
            if not locked or not db.running():
                return False
            row=locked[0]
            cid,key,op=row['connection_id'],row['object_key'],row['operation']
            data,expected=json.loads(row['data']),json.loads(row['expected'])
            Inbox(db).check(scope,cid,key,op,data,expected)
            acl=Access(db)
            external=Engine(db,acl).write(acl.definition(key),scope,cid,op,row['external_id'],data,expected,
                                         row['root_event_id'],row['correlation_id'],rid)
            if external is not None:
                finish(db,conn,row,dict(status='applied',request_id=rid,external_id=external))
    except (Fault,pymysql.MySQLError) as exc:
        with db.tx() as conn:
            locked=rows(conn,query,rid,scope,lease)
            if not locked:
                return False
            row=locked[0]
            retry=isinstance(exc,pymysql.OperationalError) or isinstance(exc,Fault) and exc.status>=500
            if retry and row['attempt_no']<8:
                execute(conn,"""UPDATE ixl_inbox SET status='pending',lease_id=NULL,lease_until=NULL,
                    next_attempt_at=UTC_TIMESTAMP(6)+INTERVAL %s SECOND WHERE request_id=%s""",
                    min(900,5*2**(row['attempt_no']-1)),rid)
            else:
                conflict=isinstance(exc,pymysql.IntegrityError) or isinstance(exc,Fault) and exc.status==409
                finish(db,conn,row,dict(request_id=rid,status='conflict' if conflict else 'rejected',
                                        problem=exc.code if isinstance(exc,Fault) else 'storage-error'),False)
    publish(scope)
    return True


def export_batch(db):
    if db.status().get('disk')=='critical':
        return
    acl=Access(db)
    with db.tx() as conn:
        work=rows(conn,"""SELECT e.* FROM ixl_exports e JOIN ixl_objects o USING(object_key)
            JOIN ixl_connections c USING(scope_id,connection_id)
            JOIN ixl_initial_exports i USING(scope_id,connection_id,object_key,batch_id,request_id)
            WHERE e.status='pending' AND o.status='active' AND c.status='active'
            ORDER BY e.created_at LIMIT 1 FOR UPDATE SKIP LOCKED""")
        if not work:
            return
        row=work[0]
        s,c,k,b=(row[n] for n in ('scope_id','connection_id','object_key','batch_id'))
        if not Delivery(db).can_export(s,c):
            return
        definition,fields=acl.grant(s,c,k,'export')
        filters=acl.filters(s,c,definition,'export',fields,None)
        after=json.loads(row['cursor_data']) if row['cursor_data'] else None
        page=Engine(db,acl).page(definition,s,c,'export',fields,filters,None,after,500,True)
        for item in page['items']:
            local=item.pop('_key')
            payload=json.dumps(item)
            execute(conn,"""INSERT INTO ixl_export_items(batch_id,object_key,local_key,scope_id,connection_id,data)
                VALUES(%s,%s,%s,%s,%s,%s)""",b,k,local,s,c,payload)
            if db.config.get("legacyMysql"):
                from .mysql_outbox import export
                export(conn,b,k,local,s,c,payload)
        status='pending' if page['next'] else 'completed'
        execute(conn,"UPDATE ixl_exports SET cursor_data=%s,captured=captured+%s,status=%s WHERE batch_id=%s",
                json.dumps(page['next']),len(page['items']),status,b)
        if status=='completed':
            finish(db,conn,row,dict(request_id=row['request_id'],status='applied',batch_id=b),False)
    publish(s)
