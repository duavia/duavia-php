import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from xml.etree import ElementTree as ET

from defusedxml.ElementTree import fromstring
from defusedxml.common import DefusedXmlException

from .shape import require

LIMIT = 1048576


def calendar_day(text):
    require(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text), "profile-date")
    return date.fromisoformat(text)


@dataclass(frozen=True)
class Node:
    name: str
    content: tuple
    attrs: dict
    when: str | None


def tag(name, *content, when=None, **attrs):
    return Node(name, content, attrs, when)


class Document:
    def __init__(self, schema, namespaces, scales):
        self.schema = schema
        self.namespaces = namespaces
        self.scales = scales

    def qualified(self, name):
        prefix, _, local = name.rpartition(":")
        return "{" + self.namespaces[prefix] + "}" + local

    def scalar(self, key, value):
        if key in self.scales:
            require(type(value) in (str, int, Decimal), "profile-number")
            value = str(value)
            scale = self.scales[key]
            require(re.fullmatch(r"[0-9]{1,18}(?:\.[0-9]{1,%d})?" % scale, value), "profile-number")
        require(isinstance(value, str) and value.strip() and len(value) <= 1024, "profile-field")
        require(not re.search(r"[\x00-\x08\x0b-\x1f\ud800-\udfff\ufffe\uffff]", value), "profile-field")
        return value

    def prepare(self, data, fields, required):
        require(type(data) is dict and data.keys() <= set(fields), "profile-fields")
        values = {k: self.scalar(k, v) for k, v in data.items() if v is not None}
        require(set(required) <= values.keys(), "profile-required")
        return values

    def write(self, data):
        def resolve(token):
            return data[token[1:]] if token.startswith("$") else token

        def assemble(spec):
            elem = ET.Element(spec.name, {k: resolve(v) for k, v in spec.attrs.items()})
            for item in spec.content:
                if isinstance(item, str):
                    elem.text = resolve(item)
                elif not item.when or item.when in data:
                    elem.append(assemble(item))
            return elem

        root = assemble(self.schema)
        for prefix, uri in self.namespaces.items():
            root.set("xmlns:" + prefix if prefix else "xmlns", uri)
        raw = ET.tostring(root, encoding="utf-8", xml_declaration=True)
        require(len(raw) <= LIMIT, "profile-size")
        return raw

    def read(self, raw):
        require(isinstance(raw, bytes) and 0 < len(raw) <= LIMIT, "profile-size")
        try:
            root = fromstring(raw, forbid_dtd=True, forbid_entities=True, forbid_external=True)
        except (DefusedXmlException, ET.ParseError, LookupError, UnicodeError) as error:
            raise ValueError("invalid-profile-xml") from error
        data = {}

        def match(token, value):
            if not token.startswith("$"):
                require(token == value, "profile-constant")
                return
            key = token[1:]
            value = self.scalar(key, value)
            if key in data:
                equal = Decimal(data[key]) == Decimal(value) if key in self.scales else data[key] == value
                require(equal, "profile-inconsistent")
            data[key] = value

        def visit(spec, element):
            require(element.tag == self.qualified(spec.name), "profile-element")
            require(element.attrib.keys() == spec.attrs.keys(), "profile-attributes")
            for key, token in spec.attrs.items():
                match(token, element.attrib[key])
            if isinstance(spec.content[0], str):
                require(not len(element), "profile-children")
                match(spec.content[0], element.text)
                return
            require(not (element.text or "").strip(), "profile-content")
            index = 0
            for child in spec.content:
                if index == len(element) or element[index].tag != self.qualified(child.name):
                    require(child.when, "profile-order")
                    continue
                visit(child, element[index])
                require(not (element[index].tail or "").strip(), "profile-content")
                index += 1
            require(index == len(element), "profile-cardinality")

        visit(self.schema, root)
        return data
