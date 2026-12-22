"""Immutable mechanism envelopes and independent structure/revision identities."""

from dataclasses import dataclass
from typing import Any

from ...io_spec import compile_formula
from .codec import canonical_json, canonical_sha256, decode_rat, seal, strict_loads
from .schema import check_schema


def unique(rows, key):
    values = {row[key] for row in rows}
    if len(values) != len(rows):
        raise ValueError(f"duplicate {key}")
    return values


def _identities(record):
    network = record["stoichiometry"]
    topology = {
        "species": network["species"],
        "reactions": [{k: v for k, v in row.items() if k != "rate_law"}
                      for row in network["reactions"]],
        "component_graph": record.get("component_graph"),
    }
    structure = canonical_sha256(topology)
    revision = {k: record[k] for k in (
        "domain_tag", "stoichiometry", "parameters", "operating_vars", "observables",
        "linear_constraints", "safety_specs", "target_model_cards",
        "proof_obligations", "unresolved_assumptions")}
    revision.update(structural_sha256=structure, formal_envelopes=record.get("formal_envelopes"))
    return structure, canonical_sha256(revision)


def check_candidate(record):
    network = record["stoichiometry"]
    species = unique(network["species"], "name")
    unique(network["reactions"], "name")
    params = unique(record["parameters"], "name")
    variables = unique(record["operating_vars"], "name")
    observables = unique(record["observables"], "name")
    unique(record["proof_obligations"], "obligation_id")
    unique(record["linear_constraints"], "constraint_id")
    unique(record["safety_specs"], "constraint_id")
    for reaction in network["reactions"]:
        involved = reaction["reactants"].keys() | reaction["products"].keys()
        if not involved or not involved <= species:
            raise ValueError("missing or unknown reaction species")
        if "rate_law" in reaction:
            compile_formula(reaction["rate_law"], params, variables | species)
    if "component_graph" in record:
        graph = record["component_graph"]
        unique(graph["nodes"], "node_id")
        ports = {node["node_id"]: node["ports"] for node in graph["nodes"]}
        for edge in graph["edges"]:
            for side in ("source", "target"):
                if edge[side + "_port"] not in ports.get(edge[side + "_node"], ()):
                    raise ValueError("unknown component port")
    previous = []
    for row in record["observables"]:
        compile_formula(row["equation"], params, variables, previous)
        previous.append(row["name"])
        if not (row["monotonic_signs"] or {}).keys() <= params | variables:
            raise ValueError("unknown monotonicity variable")
    if not record.get("formal_envelopes", {}).keys() <= observables:
        raise ValueError("unknown envelope observable")
    for row in record["safety_specs"]:
        lower, upper = row["lower_bound"], row["upper_bound"]
        if row["observable_name"] not in observables or (lower is None and upper is None):
            raise ValueError("missing safety target or bound")
        if lower is not None and upper is not None and decode_rat(lower) > decode_rat(upper):
            raise ValueError("reversed safety bounds")
    if (record["structural_sha256"], record["revision_sha256"]) != _identities(record):
        raise ValueError("candidate identity mismatch")


@dataclass(frozen=True, slots=True, init=False)
class MechanismCandidate:
    """Store canonical JSON so no nested list or mapping can mutate the candidate."""

    _json: str
    hypothesis_id: str
    structural_sha256: str
    revision_sha256: str
    candidate_sha256: str

    def __init__(self, record: dict[str, Any]):
        if type(record) is not dict or record.get("schema") != "hypothesis_candidate@1":
            raise ValueError("expected hypothesis_candidate@1")
        text = canonical_json(record)
        data = strict_loads(text)
        check_schema(data)
        check_candidate(data)
        if seal(data) != data:
            raise ValueError("candidate digest mismatch")
        object.__setattr__(self, "_json", text)
        for key in ("hypothesis_id", "structural_sha256", "revision_sha256", "candidate_sha256"):
            object.__setattr__(self, key, data[key])

    @classmethod
    def build(cls, **fields):
        """Create an unsigned proposal's identities. Use from_dict for incoming data."""
        data = dict(schema="hypothesis_candidate@1", **fields)
        if data.keys() & {"structural_sha256", "revision_sha256", "candidate_sha256"}:
            raise ValueError("build requires fields without digests")
        try:
            data["structural_sha256"], data["revision_sha256"] = _identities(data)
        except (KeyError, TypeError, AttributeError) as exc:
            raise ValueError("invalid candidate fields") from exc
        return cls(seal(data))

    @classmethod
    def from_dict(cls, record):
        return cls(record)

    @classmethod
    def from_json(cls, data):
        return cls(strict_loads(data))

    def to_dict(self):
        return strict_loads(self._json)

    def to_json(self):
        return self._json
