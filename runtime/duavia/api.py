import base64
import json
from typing import Annotated
from fastapi import APIRouter, Body, Depends, Header, Query, Request
from fastapi.responses import JSONResponse
from .access import Access, principal
from .db import Db, Fault, get_db
from .delivery import Delivery
from .engine import Engine
from .identities import as_str
from .inbox import Inbox, document
from .mysql_catalog import rows
from .openapi import OpenApi

router=APIRouter(prefix='/api')
Client=Annotated[tuple,Depends(principal)]
Database=Annotated[Db,Depends(get_db)]
Idem=Annotated[str,Header(alias='Idempotency-Key')]
Limit=Annotated[int,Query(ge=1,le=200)]


def decode(raw):
    try:
        return json.loads(raw) if raw else None
    except (ValueError,TypeError):
        raise Fault(400,'invalid-json') from None


def token(db,context,position):
    return db.seal(json.dumps([context,position])) if position else None


def after(db,context,raw):
    if not raw:
        return None
    saved,position=decode(db.open(raw))
    if saved!=context:
        raise Fault(400,'invalid-cursor')
    return position


def accepted(result):
    return JSONResponse(result,status_code=202,headers={
        'Location':'/api/requests/'+result['request_id'],'Retry-After':'3'})


@router.get('/objects/{key}')
def listing(key:str, client:Client,db:Database,limit:Limit=50,cursor:str=None,filters:str=None,sort:str=None):
    acl=Access(db)
    definition,fields=acl.grant(*client,key,'read')
    rules=acl.filters(*client,definition,'read',fields,decode(filters))
    context=[*client,key,rules,sort]
    with db.tx():
        page=Engine(db,acl).page(definition,*client,'read',fields,rules,decode(sort),after(db,context,cursor),limit,False)
        return dict(items=page['items'],next_cursor=token(db,context,page['next']))


@router.get('/objects/{key}/{remote}')
def one(key:str,remote:str,client:Client,db:Database):
    acl=Access(db)
    definition,fields=acl.grant(*client,key,'read')
    with db.tx():
        return Engine(db,acl).one(definition,*client,remote,fields)


@router.post('/objects/{key}')
def create(key:str,body:dict,client:Client,db:Database,idem:Idem):
    document(body,{'data','external_id'})
    return accepted(Inbox(db).receive(*client,idem,key,'create',body.get('external_id'),body.get('data'),{}))


@router.patch('/objects/{key}/{remote}')
def update(key:str,remote:str,body:dict,client:Client,db:Database,idem:Idem):
    document(body,{'data','expected'})
    return accepted(Inbox(db).receive(*client,idem,key,'update',remote,body.get('data'),body.get('expected',{})))


def expected_header(ixl_expected):
    try:
        return document(decode(base64.b64decode(ixl_expected+'='*(-len(ixl_expected)%4),altchars=b'-_',validate=True))) if ixl_expected else {}
    except ValueError:
        raise Fault(400,'bad-expected') from None


@router.delete('/objects/{key}/{remote}')
def delete(key:str,remote:str,client:Client,db:Database,idem:Idem,ixl_expected:Annotated[str|None,Header()]=None):
    expected=expected_header(ixl_expected)
    return accepted(Inbox(db).receive(*client,idem,key,'delete',remote,{},expected))


@router.post('/webhooks/inbound')
async def inbound(request:Request,client:Client,db:Database,idem:Idem):
    from starlette.concurrency import run_in_threadpool
    raw=await request.body()
    await run_in_threadpool(Delivery(db).verify,request,raw,*client)
    return accepted(await run_in_threadpool(Inbox(db).receive_event,*client,idem,decode(raw)))


@router.get('/requests/{request_id}')
def status(request_id:str,client:Client,db:Database):
    hits=rows(db.sql(),"""SELECT result,status,object_key,operation FROM ixl_inbox
        WHERE scope_id=%s AND connection_id=%s AND request_id=%s""",*client,request_id)
    if not hits or not Access(db).allowed(*client,hits[0]['object_key'],'inbound',hits[0]['operation']):
        raise Fault(404,'not-found')
    return decode(hits[0]['result']) or dict(request_id=request_id,status=hits[0]['status'])


def batches(db,client,suffix,*args):
    return rows(db.sql(),"""SELECT e.batch_id,e.object_key,e.status,e.captured FROM ixl_exports e
        JOIN ixl_permissions p USING(scope_id,connection_id,object_key)
        WHERE e.scope_id=%s AND e.connection_id=%s AND p.direction='inbound' AND p.operation='export' """
        +suffix,*client,*args)


def stats(db,client,item):
    result=rows(db.sql(),"""SELECT COUNT(CASE WHEN d.status='accepted' THEN 1 END) AS accepted,
        COUNT(CASE WHEN d.status='published' THEN 1 END) AS published,
        COUNT(CASE WHEN d.status IN ('blocked','failed','abandoned') THEN 1 END) AS failed
        FROM ixl_outbox o JOIN ixl_deliveries d ON d.event_id=o.event_id AND d.scope_id=o.scope_id
        WHERE o.scope_id=%s AND d.destination_id=%s AND o.batch_id=%s""",*client,item['batch_id'])[0]
    return item|result|dict(pending=item['captured']-result['accepted']-result['published']-result['failed'])


@router.get('/exports')
def exports(db:Database,client:Client,cursor:str=None,limit:Limit=50):
    context=[*client,'export-list']
    data=batches(db,client,"AND e.batch_id>%s ORDER BY e.batch_id LIMIT %s",after(db,context,cursor) or '',limit+1)
    return dict(items=[stats(db,client,i) for i in data[:limit]],
                next_cursor=token(db,context,data[limit-1]['batch_id']) if len(data)>limit else None)


@router.get('/exports/{batch}')
def batch_info(db:Database,client:Client,batch:str):
    data=batches(db,client,"AND e.batch_id=%s",batch)
    if not data:
        raise Fault(404,'not-found')
    return stats(db,client,data[0])


@router.get('/exports/{batch}/items')
def batch_items(db:Database,client:Client,batch:str,cursor:str=None,limit:Limit=50):
    key=batch_info(db,client,batch)['object_key']
    acl=Access(db)
    definition,fields=acl.grant(*client,key,'export')
    context=[*client,'items',batch]
    data=rows(db.sql(),"""SELECT local_key,data FROM ixl_export_items
        WHERE scope_id=%s AND connection_id=%s AND batch_id=%s AND local_key>%s ORDER BY local_key LIMIT %s""",
        *client,batch,after(db,context,cursor) or '',limit+1)
    engine=Engine(db,acl)
    items=[]
    for row in data[:limit]:
        raw=decode(row['data'])
        if all(acl.matches(*client,key,direction,op,raw) for direction,op in
               [('inbound','read'),('inbound','export'),('outbound','export')]):
            items.append(engine.project(definition,*client,as_str(row['local_key']),raw,fields))
    return dict(items=items,next_cursor=token(db,context,as_str(data[limit-1]['local_key'])) if len(data)>limit else None)


@router.get('/openapi.json')
def spec(client:Client,db:Database):
    return OpenApi(db).generate(*client)
