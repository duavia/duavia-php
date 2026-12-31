import json
import secrets
from decimal import Decimal
from fastapi import Depends, Request
from .db import Db, Fault, get_db


def principal(request: Request, db: Db = Depends(get_db)):
    if not db.running():
        raise Fault(503, 'unavailable')
    bearer, _, token = request.headers.get('authorization','').partition(' ')
    credential, _, secret = token.partition('.')
    if bearer.casefold() != 'bearer' or not credential or not secret:
        raise Fault(401, 'unauthorized')
    with db.sql().cursor() as cur:
        cur.execute("""SELECT a.scope_id,a.connection_id,a.material FROM ixl_credentials a
            JOIN ixl_connections b USING(scope_id,connection_id) JOIN ixl_scopes s ON s.scope_id=a.scope_id
            WHERE a.credential_id=%s AND a.kind='bearer' AND a.status='active' AND b.status='active'
            AND s.status='active' AND a.valid_from<=UTC_TIMESTAMP(6) AND a.revoked_at IS NULL
            AND (a.expires_at IS NULL OR a.expires_at>UTC_TIMESTAMP(6))""", (credential,))
        row = cur.fetchone()
    if not row or not secrets.compare_digest(db.open(row['material']).encode(),secret.encode()):
        raise Fault(401, 'unauthorized')
    return row['scope_id'], row['connection_id']


def evaluate(rule, record, level=0):
    if not rule or level>12:
        return False
    for group, fn in [('and',all),('or',any)]:
        if group in rule:
            return bool(rule[group]) and fn(evaluate(r,record,level+1) for r in rule[group])
    key, op = rule.get('field'), rule.get('op')
    if key not in record:
        return False
    val, arg = record[key], rule.get('value')
    if op=='isNull':
        return (val is None)==rule.get('value',True)
    if op=='in':
        return isinstance(arg,list) and val in arg
    if op=='eq':
        return val == arg
    if val is None or arg is None:
        return False
    if isinstance(val,str) and isinstance(arg,str) and all(t.replace('.','',1).lstrip('-').isdigit() for t in (val,arg)):
        val, arg = Decimal(val), Decimal(arg)
    try:
        return {'gt':val>arg,'gte':val>=arg,'lt':val<arg,'lte':val<=arg}.get(op,False)
    except TypeError:
        return False


class Access:
    def __init__(self, db):
        self.db = db

    def definition(self, key):
        with self.db.sql().cursor() as cur:
            cur.execute("SELECT definition FROM ixl_objects WHERE object_key=%s AND status='active'",(key,))
            row=cur.fetchone()
            if not row or not row['definition']:
                raise Fault(404,'not-found')
            return json.loads(row['definition'])

    def _rule(self, scope, connection, key, direction, op):
        with self.db.sql().cursor() as cur:
            cur.execute("""SELECT p.fields,p.record_filter FROM ixl_permissions p
                JOIN ixl_connections c USING(scope_id,connection_id) JOIN ixl_scopes s ON s.scope_id=p.scope_id
                WHERE p.scope_id=%s AND p.connection_id=%s AND p.object_key=%s AND p.direction=%s
                AND p.operation=%s AND c.status='active' AND s.status='active'""",
                (scope,connection,key,direction,op))
            return cur.fetchone()

    def allowed(self,*args):
        return bool(self._rule(*args))

    def fields(self,*args):
        row=self._rule(*args)
        return set(json.loads(row['fields'])) if row else set()

    def filter(self,*args):
        row=self._rule(*args)
        if not row:
            raise Fault(403,'denied')
        return json.loads(row['record_filter']) if row['record_filter'] else None

    def matches(self,scope,connection,key,direction,op,data):
        row=self._rule(scope,connection,key,direction,op)
        if not row:
            return False
        rule=json.loads(row['record_filter']) if row['record_filter'] else None
        return rule is None or evaluate(rule,data)

    def grant(self, scope, connection, key, op):
        definition=self.definition(key)
        operation=definition['operations'].get(op)
        if operation is None or not self.allowed(scope,connection,key,'inbound',op):
            raise Fault(403,'denied')
        fields=self.fields(scope,connection,key,'inbound',op).intersection(operation.get('fields',[]))
        if op=='export':
            fields &= set(definition['operations'].get('read',{}).get('fields',[]))
            fields &= self.fields(scope,connection,key,'inbound','read')
            fields &= self.fields(scope,connection,key,'outbound','export')
            if 'id' not in fields:
                raise Fault(403,'fields-denied')
        if op in ('read','export') and not fields:
            raise Fault(403,'fields-denied')
        return definition, fields

    def filters(self,scope,connection,definition,op,fields,filters):
        key=definition['key']
        allowed=fields.intersection(definition['operations'][op].get('filters',[]))
        def check(rule,level=0):
            if not isinstance(rule,dict) or level>8:
                raise Fault(422,'filter-invalid')
            for group in ('and','or'):
                if group in rule:
                    if set(rule)!={group} or not isinstance(rule[group],list) or not 1<=len(rule[group])<=32:
                        raise Fault(422,'filter-invalid')
                    for child in rule[group]:
                        check(child,level+1)
                    return
            if rule.get('field') not in allowed or set(rule)-{'field','op','value'}:
                raise Fault(403,'filter-denied')
        if filters is not None:
            check(filters)
        checks=[filters,self.filter(scope,connection,key,'inbound',op)]
        if op=='export':
            checks.extend([self.filter(scope,connection,key,'inbound','read'),self.filter(scope,connection,key,'outbound',op)])
        checks=[v for v in checks if v]
        return {'and':checks} if checks else None
