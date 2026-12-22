"""Bounded integers, exact wire values, and deterministic UTF-8 envelopes."""

from decimal import Decimal, InvalidOperation
from fractions import Fraction
from hashlib import sha256
import json
from math import gcd

from ...canonical import frozen_items
from ...intervals import Budget, RatInterval, outward_round

BUDGET = Budget(max_bits=256)
MAX_DEN = 10**12
DIGEST_FIELDS = {
    "domain_model_card@1": "card_sha256",
    "hypothesis_candidate@1": "candidate_sha256",
    "simulation_oracle_request@1": "request_sha256",
    "simulation_oracle_response@1": "response_sha256",
    "verification_verdict@1": "verdict_sha256",
}

# Only set-valued fields are reordered. Points, steps, formulas and tuples are sequences.
_SET_FIELDS = frozenset("""
    material_ids allowed_material_ids requested_outputs triggered_rule_ids
    supported_step_types manual_only_steps required_preconditions required_postconditions
    violations warnings indeterminate_exclusions blocked_model_cards uncovered_obligations
    proved_obligations unproved_obligations unresolved_hard_assumptions reason_codes
    model_card_sha256s oracle_request_sha256s oracle_response_sha256s affected_outputs
    allowed_set allowed literature_conditions unmodeled_gaps default_fallbacks dropped_declarations
    target_model_cards proof_obligations species reactions nodes edges parameters operating_vars
    linear_constraints safety_specs exclusion_rules known_failure_domains
""".split())


def _integer(n, budget):
    if not 1 <= budget.max_bits <= 256 or type(n) is not int or n.bit_length() > budget.max_bits:
        raise ValueError("invalid integer or max_bits exceeded")
    return n


def check_max_den(max_den):
    if type(max_den) is not int or not 1000 <= max_den <= MAX_DEN:
        raise ValueError("max_den outside [1000, 10^12]")


def decode_rat(value, *, budget=BUDGET):
    if type(value) is not dict or value.keys() != {"num", "den"}:
        raise ValueError("expected a rational pair")
    n, d = (_integer(value[k], budget) for k in ("num", "den"))
    if d < 1 or gcd(n, d) != 1:
        raise ValueError("expected reduced rational with positive denominator")
    return Fraction(n, d)


def encode_rat(value, *, budget=BUDGET):
    if type(value) not in (int, Fraction):
        raise ValueError("expected an exact number")
    return {"num": _integer(value.numerator, budget), "den": _integer(value.denominator, budget)}


def round_solver_value(value, max_den=MAX_DEN, *, budget=BUDGET):
    """Return the exact decimal point, enclosing grid interval and exact radius.

    The grid bounds only the endpoints. The exact point and radius can require
    larger denominators and remain subject to the same integer bit budget.
    """
    check_max_den(max_den)
    if type(value) not in (Decimal, str, int, float):
        raise ValueError("expected a solver decimal")
    try:
        decimal = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError("invalid solver decimal") from exc
    if not decimal.is_finite():
        raise ValueError("non-finite solver decimal")
    # Bound exponent expansion before constructing a potentially huge Fraction.
    if decimal and (abs(decimal.adjusted()) > 78 or decimal.as_tuple().exponent < -256):
        raise ValueError("solver decimal exceeds bit budget")
    exact = Fraction(decimal) if decimal else Fraction(0)
    encode_rat(exact, budget=budget)
    interval = outward_round(RatInterval.from_point(exact), max_den)
    radius = max(exact - interval.lower, interval.upper - exact)
    for x in (interval.lower, interval.upper, radius):
        encode_rat(x, budget=budget)
    return exact, interval, radius


def _reject(token):
    raise ValueError(f"forbidden numeric token: {token}")


def strict_loads(data, *, budget=BUDGET):
    _integer(0, budget)
    if isinstance(data, bytes):
        data = data.decode("utf-8")
    return json.loads(data, parse_float=_reject, parse_constant=_reject,
                      parse_int=lambda x: _integer(int(x), budget),
                      object_pairs_hook=lambda pairs: dict(frozen_items(pairs)))


def _dump(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False)


def _normalize(value, field=None):
    if type(value) is dict:
        if not all(type(k) is str for k in value):
            raise ValueError("non-string JSON key")
        return {k: _normalize(v, k) for k, v in value.items()}
    if type(value) is list:
        items = [_normalize(x) for x in value]
        if field in _SET_FIELDS:
            items.sort(key=lambda x: x if type(x) is str else _dump(x))
        return items
    if type(value) is int:
        return _integer(value, BUDGET)
    if value is None or type(value) in (str, bool):
        return value
    raise ValueError("expected exact JSON data")


def canonical_json(value):
    return _dump(_normalize(value))


def canonical_sha256(value, *, exclude=None):
    if exclude is not None:
        value = {k: v for k, v in value.items() if k != exclude}
    return sha256(canonical_json(value).encode("utf-8")).hexdigest()


def self_digest(record):
    field = DIGEST_FIELDS.get(record.get("schema"))
    if not field:
        raise ValueError("unknown envelope")
    return canonical_sha256(record, exclude=field)


def seal(record):
    """Return a copy with the envelope digest set. Validation is separate."""
    digest = self_digest(record)
    return {**record, DIGEST_FIELDS[record["schema"]]: digest}
