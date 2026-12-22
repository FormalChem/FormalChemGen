# SPDX-License-Identifier: Apache-2.0
"""Exact audit of the benchmark's reduced representation. No production imports."""
from fractions import Fraction as F
from itertools import pairwise
from math import prod

AXES = ("L", "M", "T", "I", "Theta", "N", "J")


def rational(value):
    if type(value) is dict and value.keys() == {"num", "den"}:
        n, d = value["num"], value["den"]
        if type(n) is not int or type(d) is not int or d <= 0:
            raise ValueError("invalid integer pair")
        q = F(n, d)
        if (q.numerator, q.denominator) != (n, d):
            raise ValueError("unreduced rational")
    elif type(value) in (str, int):
        q = F(value)
        if str(q) != str(value):
            raise ValueError("expected canonical fraction")
    elif type(value) is F:
        q = value
    else:
        raise ValueError("exact rational required")
    if q.denominator > 10**12 or q.numerator.bit_length() > 256:
        raise ValueError("rational exceeds budget")
    return q


def conservation(species, reactions):
    """Multiply the composition matrix by each signed stoichiometric column."""
    if not species or not reactions:
        raise ValueError("empty network")
    elements = set().union(*(s["elements"] for s in species.values()))
    if not elements:
        raise ValueError("missing elements")
    rows = [(f"L1_{key.upper()}_IMBALANCE", {k: rational(s[key]) for k, s in species.items()})
            for key in ("charge", "site")]
    rows.extend(("L1_ELEMENT_IMBALANCE",
                 {k: rational(s["elements"].get(el, 0)) for k, s in species.items()})
                for el in elements)
    errors = set()
    for column in reactions:
        nu = {k: rational(v) for k, v in column.items()}
        if not nu or not min(nu.values()) < 0 < max(nu.values()):
            raise ValueError("expected reactants and products")
        for reason, row in rows:
            if sum(v * row[k] for k, v in nu.items()):
                errors.add(reason)
    return errors


def dimensions_match(law):
    def vector(d):
        if set(d) != set(AXES):
            raise ValueError("expected seven SI axes")
        return tuple(rational(d[k]) for k in AXES)

    if not law["factors"]:
        raise ValueError("missing unit factors")
    terms = [(vector(x["dimension_7d"]), rational(x["power"])) for x in law["factors"]]
    actual = tuple(sum(v[i] * p for v, p in terms) for i in range(7))
    return actual == vector(law["result"])


def applicability(card):
    """Inclusive box and a disjunction of Kleene conjunctions of >= predicates."""
    inputs = {k: rational(v) for k, v in card["inputs"].items()}
    unknown = False
    for k, bounds in card["bounds"].items():
        lo, hi = map(rational, bounds)
        if lo > hi:
            raise ValueError("inverted domain")
        if k not in inputs:
            unknown = True
        elif not lo <= inputs[k] <= hi:
            return "hard_ood", "L2_CARD_OOD_VIOLATION"
    for rule in card["exclude_all_ge"]:
        if not rule:
            raise ValueError("empty exclusion")
        if any(k in inputs and inputs[k] < rational(v) for k, v in rule.items()):
            continue
        if rule.keys() <= inputs.keys():
            return "hard_ood", "L2_CARD_EXCLUSION_TRIGGERED"
        unknown = True
    if unknown:
        return "insufficient_evidence", "L2_CARD_EXCLUSION_INDETERMINATE"
    return "in_domain", None


def check(candidate):
    """Evaluate supplied directed cycles and sampled monotonicity, never labels."""
    errors = conservation(candidate["species"], candidate["reactions"])
    if not dimensions_match(candidate["dimension_law"]):
        errors.add("L1_DIMENSION_MISMATCH")
    if not candidate["cycles"]:
        raise ValueError("missing cycle")
    for cycle in candidate["cycles"]:
        rates = [(rational(f), rational(r)) for f, r in cycle]
        if not rates or any(min(pair) <= 0 for pair in rates) or prod(f/r for f, r in rates) != 1:
            errors.add("L1_DETAILED_BALANCE_CONFLICT")
    value, ceiling = map(rational, candidate["conversion_and_ceiling"])
    if not 0 <= value <= ceiling <= 1:
        errors.add("L1_THERMODYNAMIC_CEILING_BREACH")
    series = [(rational(x), rational(y)) for x, y in candidate["nondecreasing"]]
    if len(series) < 2 or any(a >= b for (a, _), (b, _) in pairwise(series)):
        raise ValueError("expected increasing conditions")
    if any(y > z for (_, y), (_, z) in pairwise(series)):
        errors.add("L1_MONOTONICITY_CONFLICT")
    status, reason = applicability(candidate["card"])
    return dict(physical_valid=not errors, applicability=status, allow_prediction=reason is None,
                accepted=not errors and reason is None,
                reasons=sorted(errors) + ([reason] if reason else []))
