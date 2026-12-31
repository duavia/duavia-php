import json
import re
from xml.etree import ElementTree as ET

import msgpack
from defusedxml.ElementTree import fromstring
from defusedxml.common import DefusedXmlException

from .db import Fault
from . import profiles
from .shape import require

TYPES = {"json": "application/json", "xml": "application/xml", "msgpack": "application/msgpack"}
TYPES.update({key: entry["media"] for key, entry in profiles.PROFILES.items()})
XML_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_-]{0,95}")
NIL = "{http://www.w3.org/2001/XMLSchema-instance}nil"


def validate_format(mapping):
    fmt = mapping.get("format")
    require(isinstance(fmt, str) and fmt in TYPES, "invalid-format")
    root = mapping.get("root")
    if fmt in profiles.PROFILES:
        profiles.validate_mapping(mapping)
    elif fmt == "xml":
        require(isinstance(root, str) and XML_NAME.fullmatch(root), "invalid-xml-root")
        for path in mapping["fields"].values():
            require(all(XML_NAME.fullmatch(k) for k in path.split(".")), "invalid-xml-field")
    else:
        require(root == "", "unexpected-root")


def unique(pairs):
    result = {}
    for key, value in pairs:
        if not isinstance(key, str) or key in result:
            raise ValueError()
        result[key] = value
    return result


def xml_node(node, types, path=""):
    if not XML_NAME.fullmatch(node.tag):
        raise ValueError()
    if node.attrib:
        if node.attrib == {NIL: "true"} and not len(node) and not node.text:
            return None
        raise ValueError()
    if len(node):
        if (node.text or "").strip() or any((c.tail or "").strip() for c in node):
            raise ValueError()
        return unique((c.tag, xml_node(c, types, path + "." + c.tag if path else c.tag)) for c in node)
    text = node.text or ""
    if not path and not text:
        return {}
    if types.get(path) == "boolean":
        if text not in ("true", "false"):
            raise ValueError()
        return text == "true"
    if types.get(path) == "integer":
        if not re.fullmatch(r"-?[0-9]{1,20}", text):
            raise ValueError()
        return int(text)
    return text


def decode(mapping, raw, content_type, definition):
    fmt = mapping["format"]
    media = content_type.partition(";")[0].strip().lower()
    if media != TYPES[fmt] and media not in profiles.PROFILES.get(fmt, {}).get("accepts", ()):
        raise Fault(415, "mapped-content-type")
    try:
        if fmt in profiles.PROFILES and fmt != "ixl":
            return profiles.read(mapping, raw)
        if fmt == "xml":
            root = fromstring(raw, forbid_dtd=True, forbid_entities=True, forbid_external=True)
            require(root.tag == mapping["root"], "invalid-xml-root")
            fields = mapping["fields"]
            types = {fields[f["key"]]: f["type"] for f in definition["fields"] if f["key"] in fields}
            value = xml_node(root, types)
        elif fmt == "msgpack":
            value = msgpack.unpackb(raw, raw=False, object_pairs_hook=unique, strict_map_key=True,
                                    max_map_len=4096, max_array_len=0, max_ext_len=0)
        else:
            value = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
        require(isinstance(value, dict), "invalid-document")
        return value
    except (ValueError, TypeError, RecursionError, ArithmeticError, LookupError, AttributeError, ET.ParseError,
            DefusedXmlException, msgpack.UnpackException) as exc:
        raise Fault(400, "malformed-payload") from exc


def write_xml(parent, tree):
    for name, value in tree.items():
        child = ET.SubElement(parent, name)
        if isinstance(value, dict):
            write_xml(child, value)
        elif value is None:
            child.set(NIL, "true")
        elif type(value) is bool:
            child.text = "true" if value else "false"
        else:
            text = str(value)
            require(not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", text), "xml-character")
            child.text = text


def encode(mapping, projected):
    fmt = mapping["format"]
    if fmt in profiles.PROFILES and fmt != "ixl":
        body = profiles.write(mapping, projected)
    elif fmt == "xml":
        root = ET.Element(mapping["root"])
        write_xml(root, projected)
        body = ET.tostring(root, encoding="utf-8", xml_declaration=True).replace(b"\r", b"&#13;")
    elif fmt == "msgpack":
        body = msgpack.packb(projected, use_bin_type=True)
    else:
        body = json.dumps(projected, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    if len(body) > 1048576:
        raise Fault(413, "mapped-size")
    return body, TYPES[fmt]
