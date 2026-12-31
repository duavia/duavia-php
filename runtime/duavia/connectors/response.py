import json
from http.cookies import SimpleCookie


def csrf(pool, path, headers):
    service = path.partition("/A_BusinessPartner")[0] + "/"
    fetch = {"Host": headers["Host"], "Authorization": headers["Authorization"], "X-CSRF-Token": "Fetch"}
    with pool.urlopen("GET", service, headers=fetch, preload_content=False, retries=False, redirect=False) as response:
        token = response.headers.get("X-CSRF-Token")
        if not 200 <= response.status < 300 or not token or token.lower() in ("required", "fetch"):
            return response.status
        cookies = SimpleCookie()
        for value in response.headers.getlist("Set-Cookie"):
            cookies.load(value)
        if cookies:
            headers["Cookie"] = "; ".join(k + "=" + morsel.coded_value for k, morsel in cookies.items())
        headers["X-CSRF-Token"] = token
        headers["Accept"] = "application/json"


def identifier(key, operation, raw):
    if operation == "update" and key != "shopify":
        return None
    try:
        body = json.loads(raw)
        if key == "shopify":
            if body.get("errors"):
                if any(e.get("extensions", {}).get("code") == "THROTTLED" for e in body["errors"]):
                    raise BlockingIOError("shopify-throttled")
                raise ValueError("connector-response")
            result = body["data"]["customerUpdate" if operation == "update" else "customerCreate"]
            if result["userErrors"]:
                raise ValueError("connector-rejected")
            value = result["customer"]["id"]
        elif key == "sap":
            value = body["d"]["BusinessPartner"]
        else:
            if key == "salesforce" and body["success"] is not True:
                raise ValueError("connector-rejected")
            value = body["id"]
        if type(value) not in (str, int) or not 1 <= len(str(value)) <= 160:
            raise ValueError("connector-id")
        return str(value)
    except (AttributeError, KeyError, TypeError, RecursionError, UnicodeError) as error:
        raise ValueError("connector-response") from error
