"""Atomic, closed edits on a validated hypothesis_candidate@1.

A plan has a nonempty ordered 'steps' array and optional 'rationale' tag.
Only arithmetic expressions go through the existing restricted formula parser.
Species and units are references to trusted records, never free-form payloads.
"""

from collections.abc import Mapping
from keyword import iskeyword
import re

from ....canonical import check_lean_ident
from ....io_spec import compile_formula
from ...contracts import (MechanismCandidate, canonical_json, canonical_sha256,
                          strict_loads, validate_contract)
from ...contracts.schema import check_schema

_FIELDS = {
    "add_species": {"name"},
    "remove_species": {"name"},
    "add_reaction": {"reaction"},
    "remove_reaction": {"name"},
    "update_stoichiometry": {"name", "reactants", "products"},
    "set_parameter_prior": {"name", "prior"},
    "set_operating_bounds": {"name", "bounds"},
    "set_observable_spec": {"name", "spec"},
    "add_linear_constraint": {"constraint"},
    "add_proof_obligation": {"obligation"},
}
_PROTECTED = {"evidence_level", "provenance_tier", "claim_scope"}


class EditPlanError(ValueError):
    """Stable local refusal code, separate from scientific FeedbackReason codes."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _guard(value):
    if type(value) is dict:
        if _PROTECTED.intersection(value):
            raise EditPlanError("protected_field")
        for child in value.values():
            _guard(child)
    elif type(value) is list:
        for child in value:
            _guard(child)


def _fields(obj, required, optional=()):
    if type(obj) is not dict or not required <= obj.keys() or obj.keys() - required - set(optional):
        raise EditPlanError("invalid_fields")


def _identifier(name):
    if type(name) is not str or iskeyword(name) or name in _PROTECTED:
        raise EditPlanError("invalid_identifier")
    try:
        return check_lean_ident(name)
    except ValueError as exc:
        raise EditPlanError("invalid_identifier") from exc


def _row(rows, name):
    for row in rows:
        if row["name"] == name:
            return row
    raise EditPlanError("unknown_target")


def _reaction(row, data):
    _fields(row, {"name", "reactants", "products", "reversible"}, {"rate_law"})
    _identifier(row["name"])
    species = {s["name"] for s in data["stoichiometry"]["species"]}
    for key in ("reactants", "products"):
        side = row[key]
        if type(side) is not dict or not side.keys() <= species:
            raise EditPlanError("unknown_species")
    if not (row["reactants"] or row["products"]):
        raise EditPlanError("empty_reaction")
    if "rate_law" in row:
        compile_formula(row["rate_law"], {p["name"] for p in data["parameters"]},
                        species | {v["name"] for v in data["operating_vars"]})


def _observable(data, name, spec, inputs):
    _fields(spec, set(), {"equation", "monotonic_signs", "unit_from", "discrepancy_delta"})
    if not spec:
        raise EditPlanError("empty_spec")
    rows = data["observables"]
    row = _row(rows, name)
    if "equation" in spec:
        compile_formula(spec["equation"], [p["name"] for p in data["parameters"]],
                        [v["name"] for v in data["operating_vars"]],
                        [o["name"] for o in rows[:rows.index(row)]])
    signs = spec.get("monotonic_signs")
    if signs is not None and (type(signs) is not dict or not signs.keys() <= inputs):
        raise EditPlanError("unknown_sign_target")
    if "unit_from" in spec:
        row["unit_binding"] = _row(data["parameters"] + data["operating_vars"],
                                   spec["unit_from"])["unit_binding"]
    row.update({k: v for k, v in spec.items() if k != "unit_from"})


def _apply(data, step, allowed):
    if type(step) is not dict or type(step.get("op")) is not str or step["op"] not in _FIELDS:
        raise EditPlanError("unknown_operation")
    op = step["op"]
    _fields(step, {"op"} | _FIELDS[op])
    net = data["stoichiometry"]
    inputs = {r["name"] for r in data["parameters"] + data["operating_vars"]}
    name = step.get("name")
    if op in ("add_species", "remove_species"):
        if type(name) is not str or name not in allowed or allowed[name]["name"] != name:
            raise EditPlanError("species_not_allowed")
        if op == "add_species":
            net["species"].append(allowed[name])
        else:
            row = _row(net["species"], name)
            if row != allowed[name]:
                raise EditPlanError("species_not_allowed")
            net["species"].remove(row)
    elif op == "add_reaction":
        _reaction(step["reaction"], data)
        net["reactions"].append(step["reaction"].copy())
    elif op == "remove_reaction":
        net["reactions"].remove(_row(net["reactions"], name))
    elif op == "update_stoichiometry":
        row = _row(net["reactions"], name)
        row.update(reactants=step["reactants"], products=step["products"])
        _reaction(row, data)
    elif op == "set_parameter_prior":
        _row(data["parameters"], name)["prior"] = step["prior"]
    elif op == "set_operating_bounds":
        _row(data["operating_vars"], name)["bounds"] = step["bounds"]
    elif op == "set_observable_spec":
        _observable(data, name, step["spec"], inputs)
    elif op == "add_linear_constraint":
        constraint = step["constraint"]
        _fields(constraint, {"constraint_id", "terms", "rhs", "is_barrier"})
        label = _identifier(constraint["constraint_id"])
        if any(key not in inputs for key, _ in constraint["terms"]):
            raise EditPlanError("unknown_linear_term")
        data["linear_constraints"].append(dict(constraint, description=label))
    elif op == "add_proof_obligation":
        proof = step["obligation"]
        _fields(proof, {"obligation_id", "module_path", "declaration", "premise_bindings"})
        _identifier(proof["obligation_id"])
        for key in ("module_path", "declaration"):
            if not re.fullmatch(r"(Chemlib|FormalChem)(\.[A-Za-z][A-Za-z0-9_']*)+", proof[key]):
                raise EditPlanError("invalid_proof_reference")
        targets = inputs | {r["name"] for r in net["species"] + net["reactions"] + data["observables"]}
        bindings = proof["premise_bindings"]
        if type(bindings) is not dict:
            raise EditPlanError("invalid_binding")
        for key, value in bindings.items():
            _identifier(key)
            if _identifier(value) not in targets:
                raise EditPlanError("invalid_binding")
        data["proof_obligations"].append(proof)
    # Check even intermediate values, e.g. a malformed prior overwritten later.
    check_schema(data)


def _decode(plan):
    try:
        if type(plan) in (str, bytes):
            plan = strict_loads(plan)
        plan = strict_loads(canonical_json(plan))
        _guard(plan)
        _fields(plan, {"steps"}, {"rationale"})
        if plan.get("rationale", "explore") not in ("explore", "repair"):
            raise EditPlanError("invalid_rationale")
        if type(plan["steps"]) is not list or not plan["steps"]:
            raise EditPlanError("empty_plan")
        return plan
    except EditPlanError:
        raise
    except (ValueError, TypeError, RecursionError) as exc:
        raise EditPlanError("invalid_exact_json") from exc


def apply_edit_plan(seed: MechanismCandidate, plan: dict | str | bytes, *,
                    allowed_species: Mapping[str, dict] | None = None) -> MechanismCandidate:
    """Apply to a private copy, reseal all identities and validate before returning."""
    plan = _decode(plan)
    data = seed.to_dict()
    try:
        for step in plan["steps"]:
            _apply(data, step, allowed_species or {})
        for key in ("schema", "structural_sha256", "revision_sha256", "candidate_sha256"):
            del data[key]
        data["proposer"] = "guided_edit_plan"
        data["hypothesis_id"] = "guided:" + canonical_sha256(
            {"parent": seed.candidate_sha256, "steps": plan["steps"]})
        result = MechanismCandidate.build(**data)
        validate_contract(result.to_dict())
        if result.revision_sha256 == seed.revision_sha256:
            raise EditPlanError("unchanged_candidate")
        return result
    except EditPlanError:
        raise
    except (ValueError, KeyError, TypeError, RecursionError, ArithmeticError) as exc:
        raise EditPlanError("invalid_edit") from exc
