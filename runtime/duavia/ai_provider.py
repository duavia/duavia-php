import ipaddress
import json
import re
import socket
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator
from urllib3 import HTTPConnectionPool, HTTPSConnectionPool, Timeout
from urllib3.exceptions import HTTPError

from .ai_contract import configure
from .db import Fault, ROOT
from .formats import unique
from .shape import require


LOCAL = tuple(ipaddress.ip_network(cidr) for cidr in ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12",
                                                       "192.168.0.0/16", "::1/128", "fc00::/7"))


def local_endpoint(origin):
    require(isinstance(origin, str) and re.fullmatch(r"https?://[a-zA-Z0-9.\[\]:_-]{1,260}", origin), "ai-config")
    try:
        url = urlsplit(origin)
        require(url.hostname and url.port != 0, "ai-config")
        addresses = [ipaddress.ip_address(a[4][0]) for a in socket.getaddrinfo(url.hostname, url.port,
                                                                              type=socket.SOCK_STREAM)]
    except (OSError, ValueError):
        raise Fault(422, "ai-config") from None
    require(addresses and all(any(ip in net for net in LOCAL) for ip in addresses), "ai-config")
    return url, str(min(addresses, key=lambda ip: ip.version))


def configuration(db):
    if not db.exists("openai"):
        return None
    saved = db.open(db.read("openai"))
    if saved.startswith("{"):
        return json.loads(saved)
    return dict(provider="OpenAI", apiKey=saved)


def settings(db, body):
    if body:
        require(body.keys() <= {"provider", "apiKey", "origin", "model"}, "ai-config")
        provider, key = body.get("provider", "OpenAI"), body.get("apiKey")
        require(isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9._~+/=-]{0,2048}", key), "ai-config")
        if provider == "OpenAI":
            require(not (body.keys() & {"origin", "model"}), "ai-config")
            if key:
                db.save("openai", db.seal(key))
            else:
                db.remove("openai")
        else:
            require(provider in ("Ollama", "vLLM") and isinstance(body.get("model"), str)
                    and re.fullmatch(r"[A-Za-z0-9._:/-]{1,200}", body["model"]), "ai-config")
            require(isinstance(body.get("origin"), str), "ai-config")
            body["origin"] = body["origin"].removesuffix("/")
            local_endpoint(body["origin"])
            db.save("openai", db.seal(json.dumps(body)))
    current = configuration(db)
    return dict(connected=current is not None, **{k: v for k, v in (current or {}).items() if k != "apiKey"})


def send(config, contract):
    provider = config["provider"]
    headers = {"Content-Type": "application/json", "Accept-Encoding": "identity"}
    if config["apiKey"]:
        headers["Authorization"] = "Bearer " + config["apiKey"]
    if provider == "OpenAI":
        pool = HTTPSConnectionPool("api.openai.com", port=443, cert_reqs="CERT_REQUIRED")
        path, data = "/v1/responses", contract
    else:
        origin, address = local_endpoint(config["origin"])
        headers["Host"] = origin.netloc
        if origin.scheme == "https":
            pool = HTTPSConnectionPool(address, port=origin.port or 443, assert_hostname=origin.hostname,
                                       server_hostname=origin.hostname, cert_reqs="CERT_REQUIRED")
        else:
            pool = HTTPConnectionPool(address, port=origin.port or 80)
        messages = [dict(role="system", content=contract["instructions"]), dict(role="user", content=contract["input"])]
        data = dict(model=config["model"], messages=messages, stream=False)
        fmt = contract["text"]["format"]
        if provider == "Ollama":
            path = "/api/chat"
            data["format"] = fmt["schema"]
        else:
            path = "/v1/chat/completions"
            data["response_format"] = dict(type="json_schema", json_schema={k: v for k, v in fmt.items() if k != "type"})
    try:
        with pool, pool.urlopen("POST", path, body=json.dumps(data, ensure_ascii=False).encode(), headers=headers,
                                timeout=Timeout(connect=6, total=180), retries=False, redirect=False,
                                preload_content=False) as response:
            require(response.status not in (401, 403), "ai-config")
            if response.status != 200:
                raise Fault(503, "ai-request")
            raw = response.read(1048577)
    except (HTTPError, OSError):
        raise Fault(503, "ai-request") from None
    require(len(raw) <= 1048576, "ai-response")
    return raw


def suggestion(raw, provider, schema):
    try:
        result = json.loads(raw, object_pairs_hook=unique)
        if provider == "OpenAI":
            require(result["status"] == "completed" and not result.get("error")
                    and not result.get("incomplete_details"), "ai-response")
            message, = [part for part in result["output"] if part["type"] != "reasoning"
                        or part.get("status", "completed") != "completed"]
            require(message["type"] == "message" and message["status"] == "completed", "ai-response")
            item, = message["content"]
            require(item["type"] == "output_text", "ai-response")
            content = item["text"]
        else:
            if provider == "Ollama":
                require(result["done"] is True and result.get("done_reason") != "length", "ai-response")
                message = result["message"]
            else:
                choice, = result["choices"]
                require(choice["finish_reason"] == "stop", "ai-response")
                message = choice["message"]
            content = message["content"]
        require(message["role"] == "assistant" and isinstance(content, str), "ai-response")
        proposal = json.loads(content, object_pairs_hook=unique)
        require(Draft202012Validator(schema).is_valid(proposal), "ai-response")
        return proposal
    except (ValueError, KeyError, TypeError, RecursionError, AttributeError):
        raise Fault(422, "ai-response") from None


def execute(db, actor, action, body):
    actor.require("Admin", True)
    if action == "aiSettings":
        return settings(db, body)
    config = configuration(db)
    require(config and set(body) <= {"input", "integration"} and isinstance(body.get("input"), str), "ai-config")
    contract = json.loads((ROOT / "contracts" / "openai.json").read_text(encoding="utf-8"))
    contract["input"] = body["input"]
    if "integration" in body:
        configure(contract, body["integration"])
    fmt = contract["text"]["format"]
    require(contract["store"] is False and fmt["type"] == "json_schema" and fmt["strict"] is True, "ai-config")
    result = suggestion(send(config, contract), config["provider"], fmt["schema"])
    if "integration" in body:
        require(0 < len(result["objects"]) <= 8, "ai-no-match")
        return {"integration": result}
    return {"proposal": result}
