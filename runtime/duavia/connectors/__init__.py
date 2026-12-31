import base64
import re
from urllib.parse import quote

from .catalog import CATALOG, settings
from .response import identifier, csrf


def validate(mapping):
    key, op = mapping["connector"], mapping["operation"]
    route = settings(key, op)
    paths = set(mapping["fields"].values())
    return (mapping["direction"] == "outbound" and mapping["format"] == "json"
            and mapping["method"] == route["method"] and mapping["path"] == route["path"]
            and paths and paths <= set(CATALOG[key]["fields"]) and set(route["required"]) <= paths)


def credentials(key, token, consumer=None):
    if key == "woocommerce":
        if not (isinstance(consumer, str) and re.fullmatch("ck_[a-zA-Z0-9]{40}", consumer)
                and re.fullmatch("cs_[a-zA-Z0-9]{40}", token)):
            raise ValueError("invalid-token")
        return base64.b64encode(f"{consumer}:{token}".encode()).decode()
    if not re.fullmatch(r"[!-~]{1,8192}", token):
        raise ValueError("invalid-token")
    return token


def authentication(key, secret):
    if key == "shopify":
        return {"X-Shopify-Access-Token": secret}
    return {"Authorization": ("Basic " if key == "woocommerce" else "Bearer ") + secret}


def remote_id(key, value):
    if not isinstance(value, str):
        raise ValueError("connector-id")
    if key == "shopify":
        value = value.removeprefix("gid://shopify/Customer/")
    pattern = {"shopify": "[0-9]+", "woocommerce": "[0-9]+", "hubspot": "[0-9]+",
               "salesforce": "[a-zA-Z0-9]{15}([a-zA-Z0-9]{3})?", "sap": "[a-zA-Z0-9_-]{1,10}"}
    if not re.fullmatch(pattern[key], value):
        raise ValueError("connector-id")
    return value


def prepare(key, operation, data, remote):
    spec = settings(key, operation)
    path = spec["path"]
    if operation == "update":
        value = remote_id(key, remote)
        if key == "sap":
            path = path.removesuffix("/{id}") + "(BusinessPartner='" + quote(value, safe="") + "')"
        elif key == "shopify":
            data = {**data, "id": "gid://shopify/Customer/" + value}
        else:
            path = path.replace("{id}", quote(value, safe=""))
    if key == "shopify":
        method = "customerUpdate" if operation == "update" else "customerCreate"
        query = ("mutation($input:CustomerInput!){" + method
                 + "(input:$input){customer{id} userErrors{field message}}}")
        data = {"query": query, "variables": {"input": data}}
    elif key == "sap" and operation != "update":
        data = {**data, "BusinessPartnerCategory": "2"}
    return spec["method"], path, data
