"""Pointwise model applicability and independent existential linear screening."""

from fractions import Fraction
import operator

import z3

from ...constraints import screen_box_linear_relaxation
from ...model import LinearConstraint, MechanisticModel, ParameterSpec
from ..contracts import (MechanismCandidate, applicability_status, decode_rat, encode_rat,
                         kleene_all, validate_contract)
from .physical import dimension, exact, interval


def convert(value, source, target):
    if (dimension(source) != dimension(target)
            or source["physical_quantity"] != target["physical_quantity"]):
        raise ValueError("incompatible unit bindings")
    si = value * decode_rat(source["to_si_scale"]) + decode_rat(source["to_si_offset"])
    return (si - decode_rat(target["to_si_offset"])) / decode_rat(target["to_si_scale"])


def _value(raw):
    return decode_rat(raw) if isinstance(raw, dict) else raw


def validate_card(card):
    card = validate_contract(card)
    if card["schema"] != "domain_model_card@1":
        raise ValueError("expected domain_model_card@1")
    ports = {p["name"]: p["value_type"] for p in card["ports"]["inputs"]}
    domain = card["validity_domain"]
    for key, kinds in (("continuous_bounds", {"number"}), ("categorical_domains", {"bool", "string"}),
                       ("set_domains", {"list_string"})):
        if any(ports[k] not in kinds for k in domain[key]):
            raise ValueError("domain type disagrees with port")
    for c in domain["linear_constraints"]:
        if any(ports.get(k) != "number" for k, _ in c["terms"]):
            raise ValueError("invalid linear input")
    return card


def _atom(atom, values):
    # A custom predicate without an implementation is UNKNOWN.
    if "predicate" in atom or atom["field"] not in values:
        return None
    left, right = values[atom["field"]], _value(atom["value"])
    if type(left) is not type(right):
        return None
    if atom["op"] not in ("eq", "ne") and not isinstance(left, Fraction):
        return None
    return getattr(operator, atom["op"])(left, right)


def _reduce(rules, values, violations, warnings, missing, allow_boundary):
    triggered, unknown, truths = [], [], []
    for rule in rules:
        atoms = [_atom(a, values) for a in rule["all"]]
        truths.append((rule["severity"], atoms))
        truth = kleene_all(atoms)
        if truth is None:
            unknown.append(rule["rule_id"])
        elif truth:
            triggered.append(rule["rule_id"])
    status = applicability_status(truths, out_of_bounds=bool(violations),
                                  missing_required=missing, boundary=bool(warnings))
    return dict(ood_status=status,
                allow_prediction=status == "in_domain" or (status == "boundary" and allow_boundary),
                violations=sorted(violations), warnings=sorted(warnings),
                indeterminate_exclusions=sorted(unknown), triggered_rule_ids=sorted(triggered))


def _continuous(x, spec, grid_only):
    if spec["strictly_positive"] and x <= 0:
        return False, False
    for point in spec["discrete_points"]:
        y = decode_rat(point["value"])
        tol = abs(y) * decode_rat(spec["point_rtol"]) if y else decode_rat(spec["zero_atol"])
        if abs(x - y) <= tol:
            return True, False
    if not grid_only:
        margin = decode_rat(spec["boundary_margin_rel"])
        for seg in spec["segments"]:
            lo, hi = decode_rat(seg["min"]), decode_rat(seg["max"])
            if ((lo < x or lo == x and seg["closed_min"])
                    and (x < hi or x == hi and seg["closed_max"])):
                return True, min(x - lo, hi - x) <= margin * (hi - lo)
    return False, False


def _matches_set(values, spec):
    def normalize(items):
        return set(items) if spec["case_sensitive"] else {x.casefold() for x in items}
    actual, allowed = normalize(values), normalize(spec["allowed_set"])
    return actual <= allowed if spec["match_mode"] == "subset" else bool(actual & allowed)


def _evaluate(card, inputs, allow_boundary=True):
    domain = card["validity_domain"]
    ports = {p["name"]: p for p in card["ports"]["inputs"]}
    required = {k for k, p in ports.items() if p["required"]}
    for group in ("continuous_bounds", "categorical_domains", "set_domains"):
        required.update(k for k, spec in domain[group].items() if spec["required"])
    if inputs.keys() - ports.keys():
        raise ValueError("unknown input")
    violations, warnings, values = set(), set(), {}
    types = dict(number=Fraction, string=str, bool=bool, list_string=list)
    for k, item in inputs.items():
        port = ports[k]
        binding = port["unit_binding"]
        if isinstance(item, dict) and "value" in item:
            if any(item.get(f) not in (None, binding[f]) for f in ("unit", "physical_quantity")):
                raise ValueError("unbound input unit")
            item = item["value"]
        v = exact(item) if type(item) in (dict, int, Fraction) else item
        if type(v) is not types[port["value_type"]]:
            raise ValueError("input type mismatch")
        values[k] = v
        if k in domain["continuous_bounds"]:
            spec = domain["continuous_bounds"][k]
            x = convert(v, binding, spec["unit_binding"])
            valid, near = _continuous(x, spec, domain["coverage_mode"] == "discrete_grid")
            if not valid:
                violations.add(k)
            elif near:
                warnings.add(k)
        if k in domain["categorical_domains"] and v not in domain["categorical_domains"][k]["allowed"]:
            violations.add(k)
        if k in domain["set_domains"] and not _matches_set(v, domain["set_domains"][k]):
            violations.add(k)
    missing = bool(required - values.keys()) or "missing" in card["parameter_states"].values()
    if domain["coverage_mode"] == "one_factor_at_a_time_around_baseline":
        anchor = domain["baseline_anchor"]
        missing |= values.keys() != anchor.keys() or not anchor
        if sum(values[k] != _value(anchor[k]) for k in values.keys() & anchor.keys()) > 1:
            violations.add("baseline_anchor")
    for row in domain["linear_constraints"]:
        if any(k not in values for k, _ in row["terms"]):
            missing = True
        elif sum(values[k] * decode_rat(w) for k, w in row["terms"]) > decode_rat(row["rhs"]):
            violations.add(row["constraint_id"])
    return _reduce(domain["exclusion_rules"], values, violations, warnings, missing, allow_boundary)


def evaluate_applicability(card, inputs, *, allow_boundary_prediction=True):
    """Check one point in card port units, accepting request input objects."""
    return _evaluate(validate_card(card), inputs, allow_boundary_prediction)


def compact_applicability(card):
    """Project a compact inclusive box and conjunctions into the same rule evaluator."""
    values = {k: exact(v) for k, v in card["inputs"].items()}
    bounds = card["bounds"]
    violations = {k for k, (lo, hi) in bounds.items() if k in values
                  and not exact(lo) <= values[k] <= exact(hi)}
    rules = [dict(rule_id=str(i), severity="hard_ood",
                  all=[dict(field=k, op="ge", value=encode_rat(exact(v))) for k, v in row.items()])
             for i, row in enumerate(card["exclude_all_ge"])]
    return _reduce(rules, values, violations, set(), bool(bounds.keys() - values.keys()), True)


def _linear_probe(box, constraints):
    """Prefer the midpoint. Recover a feasible witness only if it violates a row."""
    center = {k: iv.mid for k, iv in box.items()}
    if all(sum(center[k] * w for k, w in c.terms) <= c.rhs for c in constraints):
        return center
    # The shared screen reports feasibility and cores but does not expose a model.
    solver = z3.SolverFor("QF_LRA")
    values = {k: z3.Real(f"x{i}") for i, k in enumerate(sorted(box))}
    for k, iv in box.items():
        solver.add(values[k] >= str(iv.lower), values[k] <= str(iv.upper))
    for row in constraints:
        solver.add(sum(values[k] * str(w) for k, w in row.terms) <= str(row.rhs))
    if solver.check() != z3.sat:
        raise ValueError("unable to recover linear witness")
    model = solver.model()
    return {k: model.eval(v).as_fraction() for k, v in values.items()}


def linear_feasibility(record):
    """Existentially quantify both priors and controls. SAT is only a relaxation."""
    variables = record["parameters"] + record["operating_vars"]
    box = {v["name"]: interval(v.get("prior", v.get("bounds"))) for v in variables}
    if len(box) != len(variables):
        return "unknown", {}
    constraints = tuple(LinearConstraint(c["constraint_id"],
                        tuple((k, decode_rat(w)) for k, w in c["terms"]), decode_rat(c["rhs"]))
                        for c in record["linear_constraints"])
    model = MechanisticModel("linear", record["domain_tag"], linear_constraints=constraints,
                             parameters=tuple(ParameterSpec(k, iv, "1", "box") for k, iv in box.items()))
    try:
        status = screen_box_linear_relaxation(model, box, {}).status
        if status == "sat" and record["target_model_cards"]:
            return status, _linear_probe(box, constraints)
        return status, {}
    except (TimeoutError, z3.Z3Exception, KeyError, ValueError):
        return "unknown", {}


def card_inputs(record, card, point):
    """Use one deterministic diagnostic point, never infer whole-box coverage."""
    variables = {v["name"]: v for v in record["operating_vars"] + record["parameters"]}
    inputs = {}
    for port in card["ports"]["inputs"]:
        name = port["name"]
        v = variables.get(name)
        binding = port["unit_binding"]
        if v is not None:
            raw = encode_rat(convert(point[name], v["unit_binding"], binding))
        elif not port["required"] and port["default_value"] is not None:
            raw = port["default_value"]
        else:
            continue
        inputs[name] = dict(value=raw, unit=binding["unit"], physical_quantity=binding["physical_quantity"])
    return inputs


def applicability_reasons(app):
    reasons = set()
    if app["violations"]:
        reasons.add("L2_CARD_OOD_VIOLATION")
    if app["triggered_rule_ids"]:
        reasons.add("L2_CARD_EXCLUSION_TRIGGERED")
    if app["ood_status"] == "insufficient_evidence":
        reasons.add("L2_CARD_EXCLUSION_INDETERMINATE")
    return reasons


def screen_domain(record, model_cards):
    status, point = linear_feasibility(record)
    blocked, reasons, ready = set(), set(), []
    uncertain, boundary = False, False
    by_ref = {}
    for card in model_cards:
        try:
            card = validate_card(card)
            ref = card["card_ref"]
            if ref in by_ref and by_ref[ref] != card:
                raise ValueError("conflicting card identities")
            by_ref[ref] = card
        except (ValueError, TypeError, KeyError):
            uncertain = True
            reasons.add("L2_CARD_DIGEST_MISMATCH")
    targets = {t["card_ref"]: t["card_sha256"] for t in record["target_model_cards"]}
    for ref, digest in targets.items():
        card = by_ref.get(ref)
        if (not card or card["card_sha256"] != digest
                or any(t["card_ref"] == ref and t["card_sha256"] != digest
                       for t in record["target_model_cards"])):
            uncertain = True
            blocked.add(ref)
            reasons.add("L2_CARD_DIGEST_MISMATCH")
            continue
        if status != "sat":
            continue
        try:
            inputs = card_inputs(record, card, point)
            app = _evaluate(card, inputs)
            for output in card["ports"]["outputs"]:
                for obs in record["observables"]:
                    if output["name"] == obs["name"]:
                        convert(Fraction(0), obs["unit_binding"], output["unit_binding"])
        except (ValueError, TypeError):
            uncertain = True
            blocked.add(ref)
            reasons.add("L2_UNIT_CONVERSION_ERROR")
            continue
        reasons.update(applicability_reasons(app))
        boundary |= app["ood_status"] == "boundary"
        if app["allow_prediction"]:
            ready.append((card, inputs))
        else:
            blocked.add(ref)
            uncertain |= app["ood_status"] == "insufficient_evidence"
    if status == "unsat":
        reasons.add("L2_Z3_LINEAR_UNSAT")
        result = "fail"
    elif status != "sat" or uncertain:
        if status != "sat":
            reasons.add("L2_Z3_UNKNOWN_OR_TIMEOUT")
        result = "insufficient_evidence"
    elif blocked:
        result = "ood_model_blocked"
    else:
        result = "boundary_warn" if boundary else "pass"
    return dict(status=result, reason_codes=sorted(reasons), blocked_model_cards=sorted(blocked)), ready


def validate_domain(candidate, *, model_cards=()):
    if not isinstance(candidate, MechanismCandidate):
        candidate = MechanismCandidate.from_dict(candidate)
    return screen_domain(candidate.to_dict(), model_cards)[0]
