"""Draft 2020-12 subset for the bundled schemas. Only local $defs are resolved."""

from functools import cache
import json
from pathlib import Path
import re

from ...intervals import RatInterval
from ...units import Dimension7D
from .codec import DIGEST_FIELDS, decode_rat, strict_loads

_KEYWORDS = frozenset("""
    $schema title $defs $ref type minimum maximum enum const minLength maxLength pattern
    required additionalProperties properties patternProperties dependentRequired items
    minItems maxItems uniqueItems anyOf oneOf allOf if then
""".split())
_TYPES = {"integer": int, "string": str, "boolean": bool, "object": dict,
          "array": list, "null": type(None)}


def _audit(node, definitions):
    unsupported = node.keys() - _KEYWORDS
    if unsupported:
        raise ValueError(f"unsupported schema keywords {unsupported}")
    if "$ref" in node and node["$ref"] not in definitions:
        raise ValueError("expected a local definition")
    for key in ("$defs", "properties", "patternProperties"):
        for child in node.get(key, {}).values():
            _audit(child, definitions)
    for key in ("items", "if", "then", "additionalProperties"):
        if isinstance(node.get(key), dict):
            _audit(node[key], definitions)
    for key in ("allOf", "anyOf", "oneOf"):
        for child in node.get(key, []):
            _audit(child, definitions)


@cache
def schema_for(name):
    if name not in DIGEST_FIELDS:
        raise ValueError("unknown schema")
    path = Path(__file__).resolve().parents[3] / "schemas" / "v3"
    doc = strict_loads((path / (name.replace("@", ".v") + ".schema.json")).read_bytes())
    if doc["title"] != name or doc["properties"]["schema"] != {"const": name}:
        raise ValueError("schema identifier mismatch")
    _audit(doc, {"#/$defs/" + key for key in doc.get("$defs", {})})
    return doc


def _identity(value):
    # JSON equality keeps booleans distinct from integers, including inside arrays.
    return json.dumps(value, sort_keys=True, allow_nan=False)


def _check(value, node, defs, path):
    def require(condition, rule):
        if not condition:
            raise ValueError(f"{path}: {rule}")

    def matches(branch):
        try:
            _check(value, branch, defs, path)
        except ValueError:
            return False
        return True

    if "$ref" in node:
        name = node["$ref"].removeprefix("#/$defs/")
        _check(value, defs[name], defs, path)
        if name == "exact_rational":
            decode_rat(value)
        elif name == "rat_interval":
            RatInterval(decode_rat(value["lower"]), decode_rat(value["upper"]))
        elif name == "unit_binding":
            Dimension7D(**{k: decode_rat(v) for k, v in value["dimension_7d"].items()})
            require(decode_rat(value["to_si_scale"]) > 0, "nonpositive unit scale")
        elif name == "linear_constraint":
            terms = value["terms"]
            require(all(type(k) is str and type(v) is dict for k, v in terms)
                    and len({k for k, _ in terms}) == len(terms), "invalid linear terms")
    if "type" in node:
        kinds = node["type"]
        require(any(type(value) is _TYPES[k] for k in ([kinds] if isinstance(kinds, str) else kinds)),
                f"expected {kinds}")
    if "const" in node:
        require(_identity(value) == _identity(node["const"]), "const")
    if "enum" in node:
        require(_identity(value) in map(_identity, node["enum"]), "enum")
    for child in node.get("allOf", ()):
        _check(value, child, defs, path)
    if "anyOf" in node:
        require(any(map(matches, node["anyOf"])), "anyOf")
    if "oneOf" in node:
        require(sum(map(matches, node["oneOf"])) == 1, "oneOf")
    if "if" in node and "then" in node and matches(node["if"]):
        _check(value, node["then"], defs, path)

    if type(value) is dict:
        required = set(node.get("required", ()))
        for key, others in node.get("dependentRequired", {}).items():
            if key in value:
                required.update(others)
        missing = required - value.keys()
        require(not missing, f"missing {sorted(missing)}")
        props = node.get("properties", {})
        patterns = node.get("patternProperties", {})
        extra = node.get("additionalProperties", True)
        for k, v in value.items():
            children = [props[k]] if k in props else []
            children.extend(sub for regex, sub in patterns.items() if re.search(regex, k))
            if not children:
                require(extra is not False, f"unexpected {k}")
                if isinstance(extra, dict):
                    children.append(extra)
            for child in children:
                _check(v, child, defs, f"{path}.{k}")
    elif type(value) is list:
        require(node.get("minItems", 0) <= len(value) <= node.get("maxItems", len(value)), "array size")
        if node.get("uniqueItems"):
            require(len(set(map(_identity, value))) == len(value), "duplicate item")
        if "items" in node:
            for idx, item in enumerate(value):
                _check(item, node["items"], defs, f"{path}[{idx}]")
    elif type(value) is str:
        require(node.get("minLength", 0) <= len(value) <= node.get("maxLength", len(value)), "length")
        if "pattern" in node:
            require(re.search(node["pattern"], value) and not value.endswith("\n"), "pattern")
    elif type(value) is int:
        require(node.get("minimum", value) <= value <= node.get("maximum", value), "integer bounds")


def check_schema(record):
    if type(record) is not dict or type(record.get("schema")) is not str:
        raise ValueError("expected an envelope with schema")
    doc = schema_for(record["schema"])
    _check(record, doc, doc.get("$defs", {}), "$")
