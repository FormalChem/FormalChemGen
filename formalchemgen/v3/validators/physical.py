"""Integer stoichiometry and exact counterexamples to physical declarations."""

import ast
from collections import Counter
from fractions import Fraction
from math import lcm, prod

from ...canonical import to_fraction
from ...intervals import RatInterval
from ...io_spec import _exponent, _parse_formula, compile_observables
from ...units import DIM_ONE, Dimension7D
from ..contracts import MechanismCandidate, decode_rat


def exact(value):
    return decode_rat(value) if isinstance(value, dict) else to_fraction(value)


def interval(row):
    return RatInterval(decode_rat(row["lower"]), decode_rat(row["upper"]))


def dimension(binding):
    return Dimension7D(**{k: exact(v) for k, v in binding.get("dimension_7d", binding).items()})


def _net(reaction):
    net = Counter(reaction["products"])
    net.subtract(reaction["reactants"])
    return net


def conservation_residuals(network, *, boundary_fluxes=None):
    """Products minus reactants minus declared net imports, per reaction.

    Open-system imports are signed integer species coefficients, keyed by
    reaction name. No species or conserved quantity is silently discarded.
    """
    species = {s["name"]: s for s in network["species"]}
    imports = {} if boundary_fluxes is None else boundary_fluxes
    if imports.keys() - {r["name"] for r in network["reactions"]}:
        raise ValueError("unknown boundary reaction")
    residuals = {}
    for r in network["reactions"]:
        net = _net(r)
        flux = imports.get(r["name"], {})
        if any(type(n) is not int for n in flux.values()) or flux.keys() - species.keys():
            raise ValueError("invalid boundary species or flux")
        net.subtract(flux)
        atoms = Counter()
        charge = sites = 0
        for name, n in net.items():
            s = species[name]
            for element, count in s["composition"].items():
                atoms[element] += n * count
            charge += n * s["charge"]
            sites += n * s["sites"]
        residuals[r["name"]] = dict(elements=dict(atoms), charge=charge, sites=sites)
    return residuals


def _formula_dimension(expression, symbols):
    root, constants = _parse_formula(expression)

    def visit(node):
        if isinstance(node, ast.Name):
            return DIM_ONE if node.id in constants else symbols[node.id]
        if isinstance(node, ast.UnaryOp):
            return visit(node.operand)
        if isinstance(node, ast.Call):
            args = list(map(visit, node.args))
        else:
            left = visit(node.left)
            if isinstance(node.op, ast.Pow):
                return left ** _exponent(node.right, constants)
            right = visit(node.right)
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                return left / right
            args = [left, right]
        if len(set(args)) != 1:
            raise ValueError("incompatible additive dimensions")
        return args[0]

    return visit(root)


def _dimensions(record):
    symbols = {r["name"]: dimension(r["unit_binding"])
               for r in record["parameters"] + record["operating_vars"]}
    # Species in elementary rate laws denote dimensionless activities.
    activities = dict.fromkeys((s["name"] for s in record["stoichiometry"]["species"]), DIM_ONE)
    for r in record["stoichiometry"]["reactions"]:
        if "rate_law" in r:
            _formula_dimension(r["rate_law"], activities | symbols)
    for obs in record["observables"]:
        actual = _formula_dimension(obs["equation"], symbols)
        if actual != dimension(obs["unit_binding"]):
            return False
        symbols[obs["name"]] = actual
    return True


def _mass_action_ratio(reaction, fixed):
    """Recognize kf * reactants - kr * products with fixed exact coefficients."""
    root, constants = _parse_formula(reaction["rate_law"])
    if not isinstance(root, ast.BinOp) or not isinstance(root.op, ast.Sub):
        return None

    def monomial(node):
        if isinstance(node, ast.Name):
            if node.id in constants or node.id in fixed:
                return constants.get(node.id, fixed.get(node.id)), Counter()
            return Fraction(1), Counter([node.id])
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
            a, x = monomial(node.left)
            b, y = monomial(node.right)
            return a * b, x + y
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
            n = _exponent(node.right, constants)
            if n > 0 and isinstance(node.left, ast.Name):
                return Fraction(1), Counter({node.left.id: n})
        raise ValueError("unsupported monomial")

    try:
        a, left = monomial(root.left)
        b, right = monomial(root.right)
    except ValueError:
        return None
    if left == reaction["reactants"] and right == reaction["products"]:
        return a / b if min(a, b) > 0 else Fraction(0)
    return None


def _balanced_cycles(record):
    # Column elimination on stoichiometry, carrying reaction coefficients
    # alongside. Each dependent column yields a rational cycle witness.
    fixed = {p["name"]: interval(p["prior"]).lower for p in record["parameters"]
             if not interval(p["prior"]).width}
    pivots, ratios = {}, {}
    for r in record["stoichiometry"]["reactions"]:
        if not r["reversible"] or "rate_law" not in r:
            continue
        ratio = _mass_action_ratio(r, fixed)
        if ratio is None:
            continue
        if not ratio:
            return False
        ratios[r["name"]] = ratio
        coeff = {r["name"]: Fraction(1)}
        column = {k: Fraction(v) for k, v in _net(r).items()}
        for pivot, (basis, weights) in pivots.items():
            factor = column.get(pivot, 0) / basis[pivot]
            if factor:
                for target, source in ((column, basis), (coeff, weights)):
                    for name, value in source.items():
                        target[name] = target.get(name, 0) - factor * value
        pivot = next((k for k, v in column.items() if v), None)
        if pivot is not None:
            pivots[pivot] = column, coeff
        else:
            denominator = lcm(*(v.denominator for v in coeff.values()))
            powers = {k: int(v * denominator) for k, v in coeff.items()}
            if sum(abs(n) for n in powers.values()) > 65536:
                raise ArithmeticError("cycle exceeds exact evaluation budget")
            if prod(ratios[k] ** n for k, n in powers.items()) != 1:
                return False
    return True


def compile_outputs(record):
    # Never feed an unverified monotonicity claim into interval inversion.
    return compile_observables(
        [dict(name=o["name"], unit=o["unit_binding"]["unit"], formula=o["equation"])
         for o in record["observables"]],
        [p["name"] for p in record["parameters"]], [v["name"] for v in record["operating_vars"]])


def _monotonic(record):
    """Seek exact counterexamples along feasible coordinate lines, not a proof."""
    if not any(o["monotonic_signs"] for o in record["observables"]):
        return True
    params = {p["name"]: interval(p["prior"]) for p in record["parameters"]}
    bounds = params | {v["name"]: interval(v["bounds"]) for v in record["operating_vars"]}
    center = {k: v.mid for k, v in bounds.items()}
    for row, spec in zip(record["observables"], compile_outputs(record)):
        for name, sign in (row["monotonic_signs"] or {}).items():
            iv = bounds[name]
            samples = []
            for x in (iv.lower, iv.mid, iv.upper):
                point = center | {name: x}
                if any(sum(point[k] * decode_rat(w) for k, w in c["terms"]) > decode_rat(c["rhs"])
                       for c in record["linear_constraints"]):
                    continue
                samples.append(spec.evaluate_point({k: point[k] for k in params}, point))
            for a, b in zip(samples, samples[1:]):
                if (not sign and a != b) or sign * (b - a) < 0:
                    return False
    return True


def _compact_network(data):
    species = [dict(name=k, composition=v["elements"], charge=v["charge"], sites=v["site"])
               for k, v in data["species"].items()]
    reactions = []
    for index, net in enumerate(data["reactions"]):
        # Clear rational perturbation denominators separately for each column.
        coeffs = {k: exact(n) for k, n in net.items()}
        scale = lcm(*(n.denominator for n in coeffs.values()))
        net = {k: int(n * scale) for k, n in coeffs.items()}
        reactions.append(dict(name=str(index), reactants={k: -n for k, n in net.items() if n < 0},
                              products={k: n for k, n in net.items() if n > 0}))
    return dict(species=species, reactions=reactions)


def validate_physical(candidate, *, boundary_fluxes=None, cycles=(), conversion_and_ceiling=None):
    """Return L1 for an immutable candidate or a compact physical declaration."""
    if isinstance(candidate, MechanismCandidate):
        record = candidate.to_dict()
    elif "schema" in candidate:
        record = MechanismCandidate.from_dict(candidate).to_dict()
    else:
        record = None
    reasons = set()
    network = record["stoichiometry"] if record else _compact_network(candidate)
    for row in conservation_residuals(network, boundary_fluxes=boundary_fluxes).values():
        if any(row["elements"].values()):
            reasons.add("L1_ELEMENT_IMBALANCE")
        if row["charge"]:
            reasons.add("L1_CHARGE_IMBALANCE")
        if row["sites"]:
            reasons.add("L1_SITE_IMBALANCE")
    incomplete = False
    if record:
        try:
            dimensions_ok = _dimensions(record)
        except ValueError:
            dimensions_ok = False
        try:
            if not _balanced_cycles(record):
                reasons.add("L1_DETAILED_BALANCE_CONFLICT")
            if not _monotonic(record):
                reasons.add("L1_MONOTONICITY_CONFLICT")
        except (ArithmeticError, ValueError, KeyError):
            incomplete = True
        for spec in record["safety_specs"]:
            bounds = record.get("formal_envelopes", {}).get(spec["observable_name"])
            if bounds and spec["upper_bound"] is not None:
                if interval(bounds).lower > decode_rat(spec["upper_bound"]):
                    reasons.add("L1_THERMODYNAMIC_CEILING_BREACH")
    else:
        law = candidate["dimension_law"]
        dimensions_ok = prod((dimension(f) ** exact(f["power"]) for f in law["factors"]),
                             start=DIM_ONE) == dimension(law["result"])
        values = sorted((exact(x), exact(y)) for x, y in candidate["nondecreasing"])
        if any(y > v or (x == u and y != v) for (x, y), (u, v) in zip(values, values[1:])):
            reasons.add("L1_MONOTONICITY_CONFLICT")
        cycles = candidate["cycles"]
        conversion_and_ceiling = candidate["conversion_and_ceiling"]
    if not dimensions_ok:
        reasons.add("L1_DIMENSION_MISMATCH")
    for cycle in cycles:
        rates = [(exact(a), exact(b)) for a, b in cycle]
        if (not rates or any(min(a, b) <= 0 for a, b in rates)
                or prod(a for a, _ in rates) != prod(b for _, b in rates)):
            reasons.add("L1_DETAILED_BALANCE_CONFLICT")
    if conversion_and_ceiling is not None:
        conversion, ceiling = map(exact, conversion_and_ceiling)
        if conversion > ceiling:
            reasons.add("L1_THERMODYNAMIC_CEILING_BREACH")
    if incomplete and not reasons:
        return dict(status="not_run", reason_codes=["L1_NOT_RUN"])
    return dict(status="fail" if reasons else "pass", reason_codes=sorted(reasons))
