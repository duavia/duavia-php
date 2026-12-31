import json
import uuid
from contextlib import asynccontextmanager
from http import HTTPStatus

import pymysql
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from . import admin, api, setup, mapped_api
from .formats import unique
from .db import Db, Fault, ROOT
from .workers import Workers


@asynccontextmanager
async def lifespan(app):
    workers=Workers()
    workers.start()
    try:
        yield
    finally:
        workers.stop()


app=FastAPI(lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
app.include_router(admin.router)
app.include_router(api.router)
app.include_router(mapped_api.router)
app.include_router(setup.router)


def problem(status,code):
    headers={'Retry-After':'3'} if status in (429,503) else {}
    return JSONResponse({'type':'/problems/'+code,'status':status,'code':code,'detail':code.replace('-',' '),
                         'title':HTTPStatus(status).phrase,'instance':'/api/problems/'+uuid.uuid4().hex},
                        status,headers=headers,media_type='application/problem+json')


@app.exception_handler(Fault)
def error(request,exc):
    return problem(exc.status,exc.code)


@app.exception_handler(HTTPException)
def http_error(request,exc):
    return problem(exc.status_code,'http-error')


@app.exception_handler(RequestValidationError)
def invalid(request,exc):
    return problem(400,'invalid-request')


@app.exception_handler(pymysql.MySQLError)
def database(request,exc):
    if isinstance(exc,pymysql.IntegrityError):
        return problem(409,'constraint')
    return problem(503,'database-unavailable')


@app.exception_handler(Exception)
def internal(request,exc):
    return problem(500,'internal-error')


@app.middleware('http')
async def guard(request:Request,call_next):
    path=request.url.path
    local=request.headers.get('host') in ('localhost:8080','127.0.0.1:8080','[::1]:8080')
    source='https://'+request.headers.get('host','')
    db=Db()
    assets=path.startswith('/admin/assets/')
    if path.startswith('/setup') or (local and assets):
        if not local or request.headers.get('origin',source)!=source:
            return problem(403,'origin')
        if db.ready() and not path.startswith('/setup/cli/') and not assets:
            return problem(404,'not-found')
    elif path.startswith('/admin') or path.startswith('/api/'):
        field='adminOrigin' if path.startswith('/admin') else 'apiOrigin'
        if not db.ready() or db.config.get(field)!=source:
            return problem(404,'not-found')
    else:
        return problem(404,'not-found')
    if request.headers.get('content-encoding','identity')!='identity':
        return problem(415,'unsupported-encoding')
    if request.method in ('POST','PATCH','DELETE'):
        raw=await request.body()
        if len(raw)>1048576:
            return problem(413,'limit')
        if raw and not path.startswith('/api/mapped/'):
            try:
                if request.method=='DELETE' or not isinstance(json.loads(raw,object_pairs_hook=unique),dict):
                    return problem(400,'invalid-body')
            except (ValueError,RecursionError):
                return problem(400,'invalid-json')
    return await call_next(request)


@app.get('/setup')
@app.get('/admin')
@app.get('/admin/')
def index():
    return FileResponse(ROOT/'static/index.html')


app.mount('/admin/assets',StaticFiles(directory=ROOT/'static/admin/assets'))
