"""Structural conservation checks and an exact rational QF_LRA relaxation."""
from collections import defaultdict
from dataclasses import dataclass
import re

import z3

from .canonical import CanonicalMixin
from .ir import (
    CHECK_SCREEN_PARAM_BOUNDS, CHECK_SCREEN_PORT_TYPE, CHECK_SCREEN_SIMPLEX_STRUCTURE,
    CHECK_SCREEN_STOICHIOMETRY, CHECK_SCREEN_Z3_LINEAR_FEASIBILITY, STATUS_SCREEN_FEASIBLE,
    STATUS_SCREEN_REJECTED, CheckResult, ComposedSystem, LinearBound,
)


@dataclass(frozen=True, slots=True)
class ScreenReport(CanonicalMixin):
    status: str
    failed_check_id: str | None
    checks: tuple[CheckResult, ...]
    unsat_core: tuple[str, ...]
    system_sha256: str


_CARRIER_COMP = re.compile(r"^[a-z][a-z0-9_]*@[a-z][a-z0-9_.-]*$")


def _ports(system):
    ports, driven = {}, set()
    for node, morphism in system.nodes:
        for side, group in (("in", morphism.inputs), ("out", morphism.outputs)):
            for port in group:
                if "@" in port.carrier and _CARRIER_COMP.fullmatch(port.carrier) is None:
                    raise ValueError(f"Invalid compartment carrier {port.carrier!r} on {(node, side, port.name)}")
                key = (node, side, port.name)
                if key in ports or side != port.direction:
                    raise ValueError(f"Ambiguous or misdirected port {key}")
                ports[key] = port
    for wire in system.wires:
        source = (wire.source_node, "out", wire.source_port)
        target = (wire.target_node, "in", wire.target_port)
        if source not in ports or target not in ports:
            raise ValueError(f"Missing endpoint {source} -> {target}")
        src, dst = ports[source], ports[target]
        if (src.dimension != dst.dimension or src.quantity_kind != dst.quantity_kind
                or src.carrier != dst.carrier or wire.carrier != src.carrier):
            raise ValueError(f"Incompatible ports {source} -> {target}")
        if target in driven:
            raise ValueError(f"Multiple drivers for {target}")
        driven.add(target)
    return ports


def _columns(system):
    names = {s.name for s in system.species}
    for node, morphism in system.nodes:
        for reaction in morphism.reactions:
            delta = defaultdict(int)
            for sign, side in ((-1, reaction.reactants), (1, reaction.products)):
                for name, count in side:
                    if name not in names or count <= 0:
                        raise ValueError(f"Invalid species or coefficient {name}={count} in {reaction.name}")
                    delta[name] += sign * count
            yield (node, reaction.name), delta


def _stoichiometry(system):
    if not any(m.reactions for _, m in system.nodes):
        return "No reactions declared; stoichiometric balance is vacuous"
    if len({s.name for s in system.species}) != len(system.species):
        raise ValueError("Ambiguous species declarations")
    rows = defaultdict(dict)
    for s in system.species:
        for element, count in (*s.composition, ("sites", s.sites), ("charge", s.charge)):
            rows[element][s.name] = count
    for reaction, delta in _columns(system):
        for quantity, row in sorted(rows.items()):
            residual = sum(row.get(name, 0) * n for name, n in delta.items())
            if residual:
                raise ValueError(f"{reaction}: {quantity} residual {residual}")
    return "Every reaction conserves elements, sites and charge"


def _constraints(system):
    yield from ((None, c) for c in system.system_constraints)
    for node, morphism in system.nodes:
        yield from ((node, c) for c in morphism.constraints)


def _simplexes(system):
    species = {s.name for s in system.species}
    for _, c in _constraints(system):
        if c.kind != "simplex_pool":
            continue
        if not c.terms or c.strict or c.rhs <= 0 or any(not n or w <= 0 for n, w in c.terms):
            raise ValueError(f"Invalid weighted simplex {c.constraint_id}")
        weights = dict(c.terms)
        if weights.keys() <= species:
            for reaction, delta in _columns(system):
                if sum(w * delta.get(name, 0) for name, w in c.terms):
                    raise ValueError(f"{reaction} does not preserve pool {c.constraint_id}")
    return "Declared simplex pools have positive weights and conserved species inventories"


def _parameters(system):
    bounds = dict(system.parameter_bounds)
    values = dict(system.parameter_values)
    declared = set()
    for node, morphism in system.nodes:
        for spec in morphism.parameters:
            name = spec.parameter
            declared.add(name)
            if name in values and not LinearBound(spec.lower, spec.upper).contains(values[name]):
                raise ValueError(f"{node}: {name}={values[name]} outside calibration bounds")
    for name, value in values.items():
        if name not in declared and name not in bounds:
            raise ValueError(f"No bound declared for {name}")
        if name in bounds and not bounds[name].contains(value):
            raise ValueError(f"{name}={value} outside parameter bounds")
    return "Assigned parameters satisfy declared bounds"


def _constraint_keys(system, ports):
    """Resolve every term before encoding, including non-linear theorem annotations."""
    aliases, bare_ports = defaultdict(set), defaultdict(set)
    scalars = ({s.name for s in system.species} | dict(system.parameter_bounds).keys()
               | {p.parameter for _, m in system.nodes for p in m.parameters})
    for key in ports:
        node, side, name = key
        bare_ports[name].add(key)
        for alias in (f"{node}.{side}.{name}", f"{node}.{name}"):
            aliases[alias].add(key)

    def resolve(node, name, constraint_id):
        local = {k for k in ((node, "in", name), (node, "out", name)) if k in ports}
        keys = local or aliases.get(name)
        if not keys and name in scalars:
            return (name,)
        keys = keys or bare_ports.get(name)
        if not keys:
            raise ValueError(f"{constraint_id}: undeclared variable {name!r} in {node!r}")
        if len(keys) > 1:
            raise ValueError(f"{constraint_id}: ambiguous port reference {name!r} in {node!r}")
        return next(iter(keys))

    return [(node, c, [(resolve(node, name, c.constraint_id), w) for name, w in c.terms])
            for node, c in _constraints(system)]


def _linear(system, ports, constraints):
    """Track each source declaration as one assumption, including both sides of a bound."""
    solver = z3.SolverFor("QF_LRA")
    solver.set("smt.core.minimize", True)
    labels, symbols = {}, {}

    def var(key):
        if key not in symbols:
            symbols[key] = z3.Real(f"v{len(symbols)}")
        return symbols[key]

    def track(label, expr):
        if label in labels:
            raise ValueError(f"Duplicate assertion label {label!r}")
        guard = z3.Bool(f"a{len(labels)}")
        labels[label] = guard
        solver.add(z3.Implies(guard, expr))

    def bound(label, x, limits):
        parts = []
        if limits.lower is not None:
            parts.append(x > limits.lower if limits.strict_lower else x >= limits.lower)
        if limits.upper is not None:
            parts.append(x < limits.upper if limits.strict_upper else x <= limits.upper)
        if parts:
            track(label, z3.And(*parts))

    port_aliases = defaultdict(set)
    for key in ports:
        node, side, pname = key
        for alias in (f"{node}.{side}.{pname}", f"{node}.{pname}"):
            port_aliases[alias].add(key)

    def param_key(name):
        matches = port_aliases.get(name)
        if matches:
            if len(matches) > 1:
                raise ValueError(f"Ambiguous port parameter alias {name!r}")
            return next(iter(matches))
        return (name,)

    for key, port in ports.items():
        bound(f"port:{key!r}", var(key), port.bounds)
    for i, w in enumerate(system.wires):
        track(f"wire:{i}", var((w.source_node, "out", w.source_port))
              == var((w.target_node, "in", w.target_port)))
    for name, limits in system.parameter_bounds:
        bound(f"parameter:{name}", var(param_key(name)), limits)
    for name, value in system.parameter_values:
        track(f"value:{name}", var(param_key(name)) == value)
    for node, morphism in system.nodes:
        for spec in morphism.parameters:
            bound(f"calibration:{(node, spec.parameter)!r}", var((spec.parameter,)),
                  LinearBound(spec.lower, spec.upper))

    for node, c, resolved in constraints:
        if c.kind not in ("affine_le", "affine_eq", "simplex_pool"):
            continue
        terms = [(var(key), w) for key, w in resolved]
        lhs = sum((x * w for x, w in terms), z3.RealVal(0))
        if c.kind == "affine_le":
            expr = lhs < c.rhs if c.strict else lhs <= c.rhs
        else:
            if c.strict:
                raise ValueError(f"Strict equality {c.constraint_id!r}")
            expr = lhs == c.rhs
            if c.kind == "simplex_pool":
                expr = z3.And(expr, *(x >= 0 for x, _ in terms))
        track(c.constraint_id if node is None else f"{node}:{c.constraint_id}", expr)
    result = solver.check(*labels.values())
    if result == z3.sat:
        return ()
    if result != z3.unsat:
        raise ValueError(f"QF_LRA returned {result}: {solver.reason_unknown()}")
    core = set(solver.unsat_core())
    return tuple(label for label, guard in labels.items() if guard in core)


def screen_system(system: ComposedSystem) -> ScreenReport:
    checks, core = [], ()

    def run(check_id, operation):
        try:
            message = operation()
            checks.append(CheckResult(check_id, True, message))
        except ValueError as error:
            checks.append(CheckResult(check_id, False, str(error)))

    ports = {}

    def validate_ports():
        ports.update(_ports(system))
        return "Wires have compatible signatures and each input has at most one driver"

    constraints = []

    def validate_parameters():
        message = _parameters(system)
        if checks[0].passed:
            constraints.extend(_constraint_keys(system, ports))
        return message

    def feasibility():
        nonlocal core
        if not checks[0].passed:
            raise ValueError("Invalid port graph prevents encoding wire equalities")
        if not checks[-1].passed:
            raise ValueError("Invalid declarations prevent linear encoding")
        core = _linear(system, ports, constraints)
        if core:
            raise ValueError(f"Inconsistent declarations: {core}")
        return "Exact rational linear relaxation is feasible"

    run(CHECK_SCREEN_PORT_TYPE, validate_ports)
    run(CHECK_SCREEN_STOICHIOMETRY, lambda: _stoichiometry(system))
    run(CHECK_SCREEN_SIMPLEX_STRUCTURE, lambda: _simplexes(system))
    run(CHECK_SCREEN_PARAM_BOUNDS, validate_parameters)
    run(CHECK_SCREEN_Z3_LINEAR_FEASIBILITY, feasibility)
    failure = next((c.check_id for c in checks if not c.passed), None)
    return ScreenReport(STATUS_SCREEN_REJECTED if failure else STATUS_SCREEN_FEASIBLE,
                        failure, tuple(checks), core, system.canonical_sha256())
