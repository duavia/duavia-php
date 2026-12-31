import json
from copy import copy
from pathlib import Path

from .access import Access
from .contract_shapes import array, event, expected_header, filters, obj, page, projection, query, ref
from .shape import Shape, expected_fields
from .mapped_contract import inbound, outbound
from .rest_mapping import has_outbound, lookup

SIGNED = ["Idempotency-Key", "Content-Digest", "Signature-Input", "Signature"]
ERRORS = {400: "Syntax error", 401: "Authentication required", 403: "Operation denied", 404: "Unknown resource",
          409: "Conflict", 413: "Payload too large", 422: "Invalid command", 429: "Rate limit", 503: "Service unavailable"}


def content(schema, media="application/json"):
    return {"content": {media: {"schema": schema}}}


class OpenApi:
    def __init__(self, db):
        self.db = db
        self.access = Access(db)

    def define(self, name, schema):
        self.schemas[name] = schema
        return ref(name)

    def route(self, verb, path, operation, schema=None, params=()):
        op = {"operationId": operation, "parameters": [ref(name, "parameters") for name in params],
              "responses": {str(n): ref(f"Error{n}", "responses") for n in ERRORS}}
        if verb == "get":
            op["responses"]["200"] = {"description": "OK", **content(schema)}
        else:
            if schema:
                op["requestBody"] = {"required": True, **content(schema)}
            if "Idempotency-Key" not in params:
                op["parameters"].append(ref("Idempotency-Key", "parameters"))
            headers = {h: ref(h, "headers") for h in ("Location", "Retry-After")}
            op["responses"]["202"] = {"description": "Durably recorded", "headers": headers, **content(ref("RequestResult"))}
        self.paths.setdefault(path, {})[verb] = op
        return op["parameters"]

    def webhook(self, name, schema):
        post = {"parameters": [ref(h, "parameters") for h in SIGNED], "requestBody": {"required": True, **content(schema)},
                "responses": {"2XX": {"description": "Accepted by recipient"}}}
        self.document.setdefault("webhooks", {})[name] = {"post": post}

    def generate(self, scope, connection):
        components = json.loads((Path(__file__).parent / "contracts/http.json").read_text(encoding="utf-8"))
        self.schemas, self.paths = components["schemas"], {}
        self.items, self.received, self.published = [], [], []
        self.document = {"openapi": "3.1.1", "jsonSchemaDialect": "https://spec.openapis.org/oas/3.1/dialect/base",
                         "info": {"title": "Duavia IXL", "version": "1"}, "security": [{"bearer": []}],
                         "servers": [{"url": "/api"}], "components": components, "paths": self.paths}
        responses = components["responses"] = {}
        for code, text in ERRORS.items():
            failure = {"description": text, **content(ref("Problem"), "application/problem+json")}
            if code in {429, 503}:
                failure["headers"] = {"Retry-After": ref("Retry-After", "headers")}
            responses[f"Error{code}"] = failure
        self.route("get", "/openapi.json", "contract", {"type": "object"})
        with self.db.sql().cursor() as cur:
            cur.execute("SELECT destination,callback,topic_arn,queue_url FROM ixl_connections WHERE scope_id=%s AND connection_id=%s AND status='active'",
                        (scope, connection))
            destination = cur.fetchone()
            cur.execute("""SELECT DISTINCT p.object_key FROM ixl_permissions p JOIN ixl_objects o ON p.object_key=o.object_key
                WHERE p.scope_id=%s AND p.connection_id=%s AND o.status='active' ORDER BY p.object_key""", (scope, connection))
            keys = cur.fetchall()
        for row in keys:
            self.object_contract(scope, connection, row["object_key"], destination)
        self.finish(destination)
        return self.document

    def finish(self, destination):
        if self.items:
            self.route("get", "/exports", "listExports", page(ref("Export")), ["limit", "cursor"])
            self.route("get", "/exports/{batch_id}", "getExport", ref("Export"), ["batch_id"])
            self.route("get", "/exports/{batch_id}/items", "exportItems", page({"anyOf": self.items}), ["batch_id", "limit", "cursor"])
        else:
            self.schemas.pop("Export")
            self.schemas["RequestResult"]["properties"].pop("batch_id")
        if self.published and (destination["destination"] or destination["topic_arn"]):
            self.webhook("outbound", {"oneOf": self.published})
        if self.received:
            self.route("post", "/webhooks/inbound", "receiveEvent", {"oneOf": self.received}, SIGNED)
        if self.received or self.items:
            self.route("get", "/requests/{request_id}", "requestStatus", ref("RequestResult"), ["request_id"])
            if destination["callback"]:
                result = self.schemas["RequestResult"]
                fields = {**result["properties"], "delivery_id": ref("Identifier")}
                self.webhook("result", obj(fields, *result["required"], "delivery_id"))
        else:
            self.schemas.pop("RequestResult")

    def object_contract(self, scope, connection, key, destination):
        definition = self.access.definition(key)
        shape = Shape(definition)
        operations = definition["operations"]
        grants = {op: set(rule.get("fields", [])) & self.access.fields(scope, connection, key, "inbound", op)
                  for op, rule in operations.items()}
        read = grants.get("read", set())
        masks = self.access.masks(scope, connection, key) if read else {}
        visible = copy(shape)
        visible.fields = {k: (dict(key=k, type="string", nullable=f.get("nullable", False)) if k in masks else f)
                          for k, f in shape.fields.items()}
        path = f"/objects/{key}"
        item = path + "/{external_id}"
        if read:
            model = self.define(key + ".Read", projection(visible, read, read))
            self.route("get", item, key + ".one", model, ["external_id"])
            params = self.route("get", path, key + ".list", page(model), ["limit", "cursor"])
            allowed = (read & set(operations["read"].get("filters", []))) - masks.keys()
            if allowed:
                name = key + ".ReadFilter"
                params.append(query("filters", self.define(name, filters(shape, allowed, name))))
            order = (read & set(operations["read"].get("sort", []))) - masks.keys()
            if order:
                sort = obj({"field": {"enum": sorted(order)}, "desc": {"type": "boolean"}}, "field")
                params.append(query("sort", array(sort, 8)))
        export = grants.get("export", set()) & read & self.access.fields(scope, connection, key, "outbound", "export")
        if "id" in export:
            self.items.append(self.define(key + ".ExportItem", projection(visible, export, export)))
        mapped = has_outbound(self.db, scope, connection, key)
        for op in ("create", "update", "delete", "export"):
            rule = operations.get(op, {})
            if destination["destination"] or destination["topic_arn"] or destination["queue_url"]:
                published = (export if op == "export" else read) & self.access.fields(scope, connection, key, "outbound", op)
                if "id" in published and mapped:
                    mapping = lookup(self.db, scope, connection, key, "outbound", op)
                    if mapping and mapping["fields"].keys() <= published:
                        outbound(self, visible, mapping)
                elif "id" in published:
                    before = published & expected_fields(rule)
                    expected = projection(visible, before, []) if before else None
                    model = event(key, op, projection(visible, published, published), expected)
                    self.published.append(self.define(f"{key}.{op}.Outbound", model))
            if op == "export" or op not in operations or not definition.get("writesConfirmed"):
                continue
            if not self.access.allowed(scope, connection, key, "inbound", op):
                continue
            required, mandatory = set(rule.get("required", [])), set(rule.get("expected", []))
            conditional = set(rule.get("expectedOnChange", []))
            writable = grants[op] - (conditional - read)
            if not required <= writable or not mandatory <= read or (op == "update" and not writable):
                continue
            name = f"{key}.{op}"
            checks = (mandatory | conditional) & read
            expected = projection(shape, checks, mandatory) if checks else None
            if expected:
                expected["x-required-on-change"] = sorted(conditional & writable)
                self.define(name + ".Expected", expected)
            if op == "delete":
                params = self.route("delete", item, name, params=["external_id"])
                if expected:
                    params.append(expected_header(ref(name + ".Expected"), bool(mandatory)))
            else:
                data = projection(shape, writable, required)
                if op == "update":
                    data["minProperties"] = 1
                args = {"data": self.define(name + ".Data", data)}
                if op == "create":
                    args["external_id"] = ref("ExternalId")
                if expected:
                    args["expected"] = ref(name + ".Expected")
                command = obj(args, "data", "expected") if mandatory else obj(args, "data")
                verb, url, params = ("post", path, []) if op == "create" else ("patch", item, ["external_id"])
                self.route(verb, url, name, self.define(name + ".Command", command), params)
            payload = projection(shape, read | writable | {"id"}, required | {"id"})
            self.received.append(self.define(name + ".Inbound", event(key, op, payload, expected)))
            mapping = lookup(self.db, scope, connection, key, "inbound", op)
            if mapping:
                inbound(self, shape, mapping, writable, required, expected, mandatory)
