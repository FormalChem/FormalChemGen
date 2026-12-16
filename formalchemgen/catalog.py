"""Declarative chemical morphisms and their typed wiring interfaces."""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from types import MappingProxyType

import yaml

from . import ir
from .compose import _interface, _validate_wires, _wired_ports, ports_compatible
from .ir import ChemicalMorphism, ComposedSystem, Dimension7D
from .lean_backend import LeanLibraryBackend


class _Loader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        keys = [self.construct_object(key) for key, _ in node.value
                if key.tag != "tag:yaml.org,2002:merge"]
        if len(set(keys)) != len(keys):
            raise ValueError("duplicate YAML mapping key")
        return super().construct_mapping(node, deep)


def _dimension(data):
    if isinstance(data, Mapping):
        return Dimension7D(**data)
    if not isinstance(data, list) or len(data) != 7:
        raise ValueError("expected seven SI exponents")
    return Dimension7D(*data)


def _term(data):
    """Decode only the frozen IR's closed set of expression nodes."""
    fields = dict(data)
    node = fields.pop("node")
    types = {t.__name__: t for t in ir.LeanTerm.__args__}
    cls = types[node]
    for key in ("body", "fn", "val", "limit", "value", "lower", "upper", "lhs", "rhs"):
        if fields.get(key) is not None:
            fields[key] = _dimension(fields[key]) if cls is ir.LeanDimEq else _term(fields[key])
    if "args" in fields:
        fields["args"] = tuple(map(_term, fields["args"]))
    if "binders" in fields:
        fields["binders"] = tuple((name, _term(t)) for name, t in fields["binders"])
    return cls(**fields)


def _port(data):
    return ir.TypedPort(**{**data, "dimension": _dimension(data["dimension"]),
                           "bounds": ir.LinearBound(**data["bounds"])})


def _edge(data):
    fields = dict(data)
    if fields.get("domain_bounds") is not None:
        fields["domain_bounds"] = ir.RatInterval(**fields["domain_bounds"])
    hypotheses = []
    for hyp in fields.get("hypotheses", ()):
        hyp = dict(hyp)
        if hyp.get("lean_prop") is not None:
            hyp["lean_prop"] = _term(hyp["lean_prop"])
        hypotheses.append(ir.HypothesisRef(**hyp))
    fields["hypotheses"] = tuple(hypotheses)
    return ir.MonotoneEdgeSpec(**fields)


def _obligation(data):
    fields = dict(data)
    statement_name = fields.pop("statement_name", None)
    fields["lean_statement"] = _term(fields["lean_statement"])
    result = ir.ProofObligation(**fields)
    if statement_name is not None and statement_name != result.statement_name:
        raise ValueError("inconsistent derived statement name")
    return result


def _morphism(data):
    fields = dict(data)
    for key, decode in (("inputs", _port), ("outputs", _port), ("monotone_edges", _edge),
                        ("obligations", _obligation)):
        if key in fields:
            fields[key] = tuple(map(decode, fields[key]))
    for key, cls in (("constraints", ir.DomainConstraint), ("parameters", ir.CalibratedParameterSpec),
                     ("reactions", ir.ReactionDecl)):
        if key in fields:
            fields[key] = tuple(cls(**row) for row in fields[key])
    return ChemicalMorphism(**fields)


def _port_signature(morphism):
    return tuple(tuple(sorted(ports, key=lambda p: p.name))
                 for ports in (morphism.inputs, morphism.outputs))


@dataclass(frozen=True, slots=True, init=False, eq=False)
class MorphismCatalog:
    _morphisms: Mapping
    _domains: Mapping
    _ports: Mapping
    _signatures: Mapping

    def __init__(self, morphisms: Sequence[ChemicalMorphism]):
        records = {}
        domains, ports, signatures = defaultdict(list), defaultdict(list), defaultdict(list)
        for m in sorted(morphisms, key=lambda m: m.morphism_id):
            if m.morphism_id in records:
                raise ValueError(f"duplicate morphism_id: {m.morphism_id}")
            records[m.morphism_id] = m
            domains[m.domain_tag].append(m)
            signatures[_port_signature(m)].append(m)
            for direction, group in (("in", m.inputs), ("out", m.outputs)):
                names = set()
                for port in group:
                    if port.direction != direction or port.name in names:
                        raise ValueError(f"invalid {direction} port in {m.morphism_id}: {port.name}")
                    names.add(port.name)
                    key = direction, port.dimension, port.quantity_kind
                    endpoint = m.morphism_id, port.name
                    ports[(*key, None)].append(endpoint)
                    ports[(*key, port.carrier)].append(endpoint)
        object.__setattr__(self, "_morphisms", MappingProxyType(records))
        for name, index in (("_domains", domains), ("_ports", ports), ("_signatures", signatures)):
            object.__setattr__(self, name, MappingProxyType({k: tuple(v) for k, v in index.items()}))

    @classmethod
    def from_morphisms(cls, morphisms: Sequence[ChemicalMorphism]) -> "MorphismCatalog":
        return cls(morphisms)

    @classmethod
    def load_yaml(cls, path: Path | str) -> "MorphismCatalog":
        with Path(path).open(encoding="utf-8") as stream:
            return cls._read(stream)

    @classmethod
    def load_default_catalog(cls) -> "MorphismCatalog":
        resource = files(__package__).joinpath("catalogs", "chemlib_v05_core.yaml")
        with resource.open(encoding="utf-8") as stream:
            return cls._read(stream)

    @classmethod
    def _read(cls, stream):
        data = yaml.load(stream, Loader=_Loader)
        rows = data["morphisms"] if isinstance(data, dict) else data
        if not isinstance(rows, list):
            raise ValueError("expected a list of morphisms")
        return cls(tuple(map(_morphism, rows)))

    def get(self, morphism_id: str) -> ChemicalMorphism:
        return self._morphisms[morphism_id]

    def by_domain(self, domain_tag: str) -> tuple[ChemicalMorphism, ...]:
        return self._domains.get(domain_tag, ())

    def all_morphisms(self) -> tuple[ChemicalMorphism, ...]:
        return tuple(self._morphisms.values())

    def find_producers(self, dimension: Dimension7D, quantity_kind: str, *,
                       carrier: str | None = None) -> tuple[tuple[str, str], ...]:
        return self._ports.get(("out", dimension, quantity_kind, carrier), ())

    def find_consumers(self, dimension: Dimension7D, quantity_kind: str, *,
                       carrier: str | None = None) -> tuple[tuple[str, str], ...]:
        return self._ports.get(("in", dimension, quantity_kind, carrier), ())

    def compatible_substitutions(self, morphism: ChemicalMorphism) -> tuple[ChemicalMorphism, ...]:
        return tuple(m for m in self._signatures.get(_port_signature(morphism), ())
                     if m.morphism_id != morphism.morphism_id)

    def compatible_substitutions_for_system(self, system: ComposedSystem,
                                            node_id: str) -> tuple[ChemicalMorphism, ...]:
        """Match only used port names and types, checking every peer including fan-out."""
        original = dict(system.nodes).get(node_id)
        if original is None:
            raise ValueError(f"Unknown node {node_id!r}")
        candidates = (m for m in self.all_morphisms() if m.morphism_id != original.morphism_id)
        used = _wired_ports(system, node_id)
        if not any(used):
            outputs = _interface(original, (), None)
            return tuple(m for m in candidates if outputs & _interface(m, (), None))

        required = _interface(original, *used)
        sources, targets = _validate_wires(system)
        incident = [w for w in system.wires if node_id in (w.source_node, w.target_node)]

        def compatible(candidate):
            if not required <= _interface(candidate, *used):
                return False
            inputs = {p.name: p for p in candidate.inputs}
            outputs = {p.name: p for p in candidate.outputs}
            for w in incident:
                src = outputs[w.source_port] if w.source_node == node_id else sources[w.source_node, w.source_port]
                dst = inputs[w.target_port] if w.target_node == node_id else targets[w.target_node, w.target_port]
                if not ports_compatible(src, dst):
                    return False
            return True

        return tuple(m for m in candidates if compatible(m))

    def validate_against_backend(self, backend: LeanLibraryBackend) -> tuple[str, ...]:
        modules = set()
        for m in self.all_morphisms():
            modules.update(m.chemlib_modules)
            for edge in m.monotone_edges:
                for fqn in (edge.theorem_fqn, edge.codomain_lemma_fqn):
                    if fqn is not None:
                        modules.add(fqn.rpartition(".")[0])
        for module in sorted(modules):
            backend.qualify_module(module)
        return tuple(sorted(modules))


load_yaml = MorphismCatalog.load_yaml
load_default_catalog = MorphismCatalog.load_default_catalog
from_morphisms = MorphismCatalog.from_morphisms
