"""Exact values, deterministic serialization and declaration identifiers."""
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from fractions import Fraction
from hashlib import sha256
import json
import re
from types import MappingProxyType, UnionType
from typing import Annotated, Literal, Union, get_args, get_origin

PACKAGE_VERSION = "3.0.0"


def frozen_items(entries):
    """Return unique, key-sorted pairs from a mapping or iterable of pairs."""
    pairs = entries.items() if isinstance(entries, Mapping) else entries
    result = {}
    for key, value in pairs:
        if type(key) is not str:
            raise TypeError("entry keys must be strings")
        if key in result:
            raise ValueError(f"duplicate key: {key!r}")
        result[key] = value
    return tuple(sorted(result.items()))


def items_view(entries):
    return MappingProxyType(dict(frozen_items(entries)))


def to_fraction(value):
    if type(value) not in (Fraction, int, str):
        raise TypeError("expected an exact rational number")
    return Fraction(value)


_KEYWORDS = frozenset("by let fun forall in if then else match with do have show from return "
                      "theorem lemma def axiom opaque sorry sorryAx admit macro elab syntax".split())

def check_lean_ident(name, *, forbid_prefixes=("_audit", "Lean", "Mathlib", "Init", "Std")):
    if (type(name) is not str or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name)
            or name.startswith(forbid_prefixes) or name in _KEYWORDS):
        raise ValueError(f"invalid Lean identifier: {name!r}")
    return name


def _canonical(value):
    if isinstance(value, CanonicalMixin):
        return value.to_canonical_dict()
    if isinstance(value, Fraction):
        return str(value)
    if is_dataclass(value) and not isinstance(value, type):
        return {f.name: _canonical(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, Mapping):
        return {k: _canonical(v) for k, v in frozen_items(value)}
    if isinstance(value, (tuple, list)):
        return [_canonical(v) for v in value]
    if value is None or type(value) in (str, int, bool):
        return value
    raise TypeError(f"unsupported canonical value: {type(value).__name__}")


class CanonicalMixin:
    __slots__ = ()

    def to_canonical_dict(self):
        return {f.name: _canonical(getattr(self, f.name)) for f in fields(self)}

    def canonical_json(self):
        return json.dumps(self.to_canonical_dict(), sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False, allow_nan=False)

    def canonical_sha256(self):
        return sha256(self.canonical_json().encode("utf-8")).hexdigest()


def freeze_as(annotation, value):
    """Copy exact, immutable values according to a record field's declared type."""
    origin, args = get_origin(annotation), get_args(annotation)
    if origin is Annotated:
        for convert in args[1:]:
            value = convert(value)
        return freeze_as(args[0], value)
    if origin is tuple and isinstance(value, (tuple, list)):
        if len(args) == 2 and args[1] is Ellipsis:
            return tuple(freeze_as(args[0], x) for x in value)
        return tuple(freeze_as(t, x) for t, x in zip(args, value, strict=True))
    if origin in (UnionType, Union):
        for option in args:
            if type(value) is option:
                return value
        if Fraction in args and value is not None:
            return to_fraction(value)
    elif origin is Literal:
        if any(type(value) is type(x) and value == x for x in args):
            return value
    elif annotation is Fraction:
        return to_fraction(value)
    elif type(value) is annotation:
        return value
    raise ValueError(f"expected {annotation}, got {type(value).__name__}")
