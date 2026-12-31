import base64
import json

from .db import Fault
from .formats import unique
from .mcp_tools import cursor, invoke, next_cursor, tools, validate
from .openapi import OpenApi

CURRENT = "2026-07-28"
LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26")
VERSIONS = [CURRENT, *LEGACY]
PREFIX = "io.modelcontextprotocol/"
SERVER = {"name": "Duavia", "version": "1"}
CAPABILITIES = {"tools": {}}


def error(identifier, code, message, status=400, data=None):
    problem = dict(code=code, message=message)
    if data is not None:
        problem["data"] = data
    return dict(status=status, body=dict(jsonrpc="2.0", id=identifier, error=problem))


def complete(identifier, modern, **result):
    if modern:
        result.update(resultType="complete", _meta={PREFIX + "serverInfo": SERVER})
    return dict(status=200, body=dict(jsonrpc="2.0", id=identifier, result=result))


def unpack(value):
    if value and value.startswith("=?base64?") and value.endswith("?="):
        try:
            return base64.b64decode(value[9:-2], validate=True).decode()
        except ValueError:
            return None
    return value


def protocol(headers, identifier, method, params):
    meta = params.get("_meta", {})
    if not isinstance(meta, dict):
        return error(identifier, -32602, "Invalid metadata")
    version = headers.get("version")
    body = meta.get(PREFIX + "protocolVersion")
    modern = body is not None or version == CURRENT or method == "server/discover"
    if version is not None and version not in VERSIONS:
        return error(identifier, -32022, "Unsupported protocol version", data=dict(supported=VERSIONS, requested=version))
    if modern:
        if not isinstance(body, str) or not isinstance(meta.get(PREFIX + "clientCapabilities"), dict):
            return error(identifier, -32602, "Invalid metadata")
        if body != version or version != CURRENT or headers.get("method") != method:
            return error(identifier, -32020, "Header mismatch")
        if method == "tools/call" and (not headers.get("name") or unpack(headers["name"]) != params.get("name")):
            return error(identifier, -32020, "Header mismatch")
    return modern


def list_tools(db, client, params, catalog):
    after = cursor(db, client, "tools/list", params.get("cursor"))
    names = sorted(catalog)
    if after is not None:
        names = [name for name in names if name > after]
    page = {"tools": [catalog[name] for name in names[:50]]}
    if len(names) > 50:
        page["nextCursor"] = next_cursor(db, client, "tools/list", names[49])
    return page


def serve(db, client, headers, encoded, run):
    try:
        request = json.loads(base64.b64decode(encoded, validate=True).decode(), object_pairs_hook=unique)
    except (ValueError, RecursionError):
        return error(None, -32700, "Parse error")
    if not isinstance(request, dict) or request.get("jsonrpc") != "2.0" or not isinstance(request.get("method"), str):
        return error(None, -32600, "Invalid request")
    method, identifier, params = request["method"], request.get("id"), request.get("params", {})
    if "id" not in request and method.startswith("notifications/"):
        return dict(status=202, body=None)
    if type(identifier) not in (str, int):
        return error(None, -32600, "Invalid request")
    if not isinstance(params, dict):
        return error(identifier, -32602, "Invalid params")
    modern = protocol(headers, identifier, method, params)
    if isinstance(modern, dict):
        return modern
    if method == "initialize" and not modern:
        version = params.get("protocolVersion")
        if not isinstance(version, str) or not isinstance(params.get("capabilities"), dict):
            return error(identifier, -32602, "Invalid params")
        return complete(identifier, False, protocolVersion=version if version in LEGACY else LEGACY[0],
                        capabilities=CAPABILITIES, serverInfo=SERVER)
    if method == "server/discover":
        return complete(identifier, modern, capabilities=CAPABILITIES, supportedVersions=VERSIONS)
    if method == "ping":
        return complete(identifier, modern)
    if method not in ("tools/list", "tools/call"):
        return error(identifier, -32601, "Method not found", 404 if modern else 200)
    catalog = {tool["name"]: tool for tool in tools(OpenApi(db).generate(*client))}
    try:
        if method == "tools/list":
            return complete(identifier, modern, **list_tools(db, client, params, catalog))
        name, args = params.get("name"), params.get("arguments", {})
        if not isinstance(name, str) or name not in catalog:
            return error(identifier, -32602, "Unknown tool")
        validate(catalog[name], args)
    except Fault as fault:
        return error(identifier, -32602, fault.code)
    try:
        result = invoke(db, client, name, args, run)
        failed = False
    except Fault as fault:
        result, failed = dict(status=fault.status, code=fault.code), True
    text = json.dumps(result, ensure_ascii=False, default=str)
    return complete(identifier, modern, isError=failed, content=[dict(type="text", text=text)], structuredContent=result)
