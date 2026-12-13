"""Exact structural checks and a QF_LRA relaxation of mechanism connections."""

import z3

from .nh3_thermal_models import site_pools
from .schema import (
    CHECK_SCREEN_PARAM_BOUNDS, CHECK_SCREEN_PORT_TYPE, CHECK_SCREEN_SIMPLEX_STRUCTURE,
    CHECK_SCREEN_STOICHIOMETRY, CHECK_SCREEN_Z3_LINEAR_FEASIBILITY, STATUS_SCREEN_FEASIBLE,
    STATUS_SCREEN_REJECTED, CheckResult, LinearBound, MechanismGraph, ScreenReport, spec_parameters,
)


def _check_ports(graph: MechanismGraph) -> CheckResult:
    check = CHECK_SCREEN_PORT_TYPE
    ports = {}
    if len(graph.node_map()) != len(graph.nodes):
        return CheckResult(check, False, "Duplicate node ID")
    for node in graph.nodes:
        ids = [c.constraint_id for c in node.derived_constraints]
        if len(set(ids)) != len(ids):
            return CheckResult(check, False, f"Duplicate constraint ID on {node.node_id}")
        for direction, group in (("in", node.inputs), ("out", node.outputs)):
            for port in group:
                key = (node.node_id, direction, port.name)
                if key in ports or port.direction != direction:
                    return CheckResult(check, False, f"Ambiguous or misdirected port {key}")
                if port.quantity_kind == "surface_coverage" and port.carrier not in graph.surface_species:
                    return CheckResult(check, False, f"Unknown surface coverage carrier {port.carrier!r}")
                ports[key] = port

    connected = set()
    for wire in graph.wires:
        src = (wire.source_node, "out", wire.source_port)
        dst = (wire.target_node, "in", wire.target_port)
        if src not in ports or dst not in ports:
            missing = src if src not in ports else dst
            return CheckResult(check, False, f"Unknown wire endpoint {missing}")
        source, target = ports[src], ports[dst]
        for field in ("dimension", "quantity_kind", "carrier"):
            if getattr(source, field) != getattr(target, field):
                return CheckResult(check, False, f"{field} mismatch on {src} -> {dst}")
        if wire.carrier != source.carrier:
            return CheckResult(check, False, f"Wrong wire carrier {wire.carrier!r} on {src} -> {dst}")
        if dst in connected:
            return CheckResult(check, False, f"Multiple wires drive {dst}")
        connected.add(dst)
    for key, port in ports.items():
        if port.direction == "in" and port.required and key not in connected:
            return CheckResult(check, False, f"Required input {key} has no driver")
    return CheckResult(check, True, "All connections match and required inputs have one driver")


def _reaction_columns(graph):
    """Build sparse columns of S with signed integer coefficients."""
    species = graph.species_map()
    if len(species) != len(graph.species):
        raise ValueError("Duplicate species name")
    columns = []
    for reaction in graph.all_reactions():
        column = {}
        for sign, side in ((-1, reaction.reactants), (1, reaction.products)):
            for name, count in side:
                if name not in species or type(count) is not int or count <= 0:
                    raise ValueError(f"Invalid species or coefficient {name!r}={count} in {reaction.name}")
                column[name] = column.get(name, 0) + sign * count
        columns.append((reaction.name, column))
    return columns


def _conservation_checks(graph):
    stoich = CHECK_SCREEN_STOICHIOMETRY
    simplex = CHECK_SCREEN_SIMPLEX_STRUCTURE
    try:
        columns = _reaction_columns(graph)
    except ValueError as exc:
        return CheckResult(stoich, False, str(exc)), CheckResult(simplex, False, str(exc))

    # Rows of E use species names as coordinates, as do the columns of S.
    rows = {}
    for species in graph.species:
        for element, count in species.composition:
            rows.setdefault(element, {})[species.name] = count
    rows = {element: rows[element] for element in sorted(rows)}
    rows["sites"] = {s.name: s.sites for s in graph.species}
    rows["charge"] = {s.name: s.charge for s in graph.species}

    def balance(check, conserved_qty, row):
        if any(type(value) is not int for value in row.values()):
            return CheckResult(check, False, f"Noninteger {conserved_qty} inventory")
        for reaction, column in columns:
            residual = sum(row.get(name, 0) * delta for name, delta in column.items())
            if residual:
                details = (("conserved_qty", conserved_qty), ("reaction_name", reaction),
                           ("residual", str(residual)))
                return CheckResult(check, False, f"{reaction}: {conserved_qty} residual {residual}", details)
        return None

    stoich_result = CheckResult(stoich, True, "Every reaction conserves elements, sites and charge")
    if not columns:
        stoich_result = CheckResult(stoich, False, "A mechanism requires at least one reaction")
    elif graph.kinetic_spec.family == "oer_surface":
        electrons = sum(column.get("e_minus", 0) for _, column in columns)
        if electrons != graph.kinetic_spec.n_electrons:
            stoich_result = CheckResult(stoich, False, f"Cycle transfers {electrons} electrons, "
                                       f"expected {graph.kinetic_spec.n_electrons}")
    for quantity, row in rows.items():
        failure = balance(stoich, quantity, row)
        if failure:
            stoich_result = failure
            break

    surface = graph.surface_species
    if not surface or len(set(surface)) != len(surface):
        return stoich_result, CheckResult(simplex, False, "Expected distinct nonempty surface species")
    for name in surface:
        if rows["sites"].get(name) != 1:
            return stoich_result, CheckResult(simplex, False, f"Expected one site for surface species {name!r}")
    simplex_result = (balance(simplex, "sites", rows["sites"])
                      or balance(simplex, "surface_sites", dict.fromkeys(surface, 1))
                      or CheckResult(simplex, True, "Reaction steps preserve the surface simplex"))
    if graph.kinetic_spec.family in ("nh3_thermal", "nh3_electro"):
        try:
            for i, pool in enumerate(site_pools(graph)):
                failure = balance(simplex, f"site_pool_{i}", dict.fromkeys(pool, 1))
                if failure:
                    return stoich_result, failure
        except ValueError as exc:
            return stoich_result, CheckResult(simplex, False, str(exc))
    if graph.kinetic_spec.family == "her_surface":
        names = {name for name, _ in columns}
        for name in ("volmer", "heyrovsky", "tafel"):
            if getattr(graph.kinetic_spec, f"has_{name}") != (name in names):
                return stoich_result, CheckResult(simplex, False, f"has_{name} disagrees with reactions")
    return stoich_result, simplex_result


def _check_parameters(graph):
    check = CHECK_SCREEN_PARAM_BOUNDS
    bounds = graph.bound_map()
    parameters = graph.param_map()
    for name, value in graph.parameters:
        if name not in bounds or not bounds[name].contains(value):
            return CheckResult(check, False, f"{name}={value} has no matching admissible bound")
    for name in bounds:
        if name not in parameters:
            return CheckResult(check, False, f"Bound has no parameter {name!r}")
    for node in graph.nodes:
        seen = set()
        for declaration in node.calibrated_params:
            name = declaration.parameter
            if name in seen or name not in parameters:
                return CheckResult(check, False, f"Duplicate or unknown calibrated parameter {name!r} on {node.node_id}")
            seen.add(name)
            lo, hi = declaration.lower, declaration.upper
            if (lo is not None and hi is not None and lo > hi
                    or any(x is not None and not bounds[name].contains(x) for x in (lo, hi))):
                return CheckResult(check, False, f"Inadmissible calibration interval for {name!r} on {node.node_id}")
    spec = graph.kinetic_spec
    for name, value in spec_parameters(spec):
        if parameters.get(name) != value:
            return CheckResult(check, False, f"Parameter {name} disagrees with kinetic value {value}")
    referenced = {name for step in graph.all_reactions() for name in step.param_names}
    if missing := referenced - parameters.keys():
        return CheckResult(check, False, f"Missing reaction parameters: {sorted(missing)}")
    if spec.family == "oer_surface":
        if bounds["n_electrons"] != LinearBound(4, 4):
            return CheckResult(check, False, "The OER cycle requires a fixed four-electron bound")
        if not spec.is_wegscheider_balanced():
            return CheckResult(check, False, "OER rate parameters violate Wegscheider balance")
    if spec.family == "catalytic_reactor" and bounds["n_cstr_stages"] != LinearBound(1, None):
        return CheckResult(check, False, "Expected a positive integer stage domain")
    return CheckResult(check, True, "All parameters agree with kinetics and satisfy their exact bounds")


def _check_linear(graph):
    check = CHECK_SCREEN_Z3_LINEAR_FEASIBILITY
    solver = z3.SolverFor("QF_LRA")
    solver.set("smt.core.minimize", True)
    descriptions = {}

    def track(constraint, description):
        label = f"constraint_{len(descriptions)}"
        descriptions[label] = description
        solver.assert_and_track(constraint, label)

    def rational(value):
        return z3.Q(value.numerator, value.denominator)

    coverages = {name: z3.Real(f"theta_{i}") for i, name in enumerate(graph.surface_species)}
    for name, theta in coverages.items():
        track(theta >= 0, f"coverage({name}) >= 0")
    if graph.kinetic_spec.family in ("nh3_thermal", "nh3_electro"):
        try:
            for i, pool in enumerate(site_pools(graph)):
                track(z3.Sum([coverages[s] for s in pool]) == z3.Q(1, 1), f"sum of pool {i} coverages = 1")
        except ValueError as exc:
            return CheckResult(check, False, str(exc))
    else:
        track(z3.Sum(list(coverages.values())) == z3.Q(1, 1), "sum of surface coverages = 1")

    variables = {}
    for node in graph.nodes:
        for direction, group in (("in", node.inputs), ("out", node.outputs)):
            for port in group:
                key = (node.node_id, direction, port.name)
                var = z3.Real(f"port_{len(variables)}")
                variables[key] = var
                endpoint = f"{node.node_id}.{port.name} ({direction})"
                if port.quantity_kind == "surface_coverage" and port.carrier in coverages:
                    track(var == coverages[port.carrier], f"{endpoint} = coverage({port.carrier})")
                bound = port.bounds
                if bound.lower is not None:
                    value = rational(bound.lower)
                    track(var > value if bound.strict_lower else var >= value,
                          f"{endpoint} {'>' if bound.strict_lower else '>='} {bound.lower}")
                if bound.upper is not None:
                    value = rational(bound.upper)
                    track(var < value if bound.strict_upper else var <= value,
                          f"{endpoint} {'<' if bound.strict_upper else '<='} {bound.upper}")

    for wire in graph.wires:
        src = (wire.source_node, "out", wire.source_port)
        dst = (wire.target_node, "in", wire.target_port)
        if src not in variables or dst not in variables:
            return CheckResult(check, False, f"Cannot encode equality for {src} -> {dst}")
        track(variables[src] == variables[dst], f"{src} = {dst}")

    result = solver.check()
    if result == z3.unsat:
        labels = {str(label) for label in solver.unsat_core()}
        conflict = "; ".join(desc for label, desc in descriptions.items() if label in labels)
        return CheckResult(check, False, f"Inconsistent constraints: {conflict}")
    if result != z3.sat:
        return CheckResult(check, False, f"QF_LRA solver returned {result}: {solver.reason_unknown()}")
    return CheckResult(check, True, "Port domains, wire equalities and surface simplex are feasible")


def screen_mechanism(graph: MechanismGraph) -> ScreenReport:
    """Run every check in contract order, retaining the first failure as the counterexample."""
    checks = (_check_ports(graph), *_conservation_checks(graph),
              _check_parameters(graph), _check_linear(graph))
    for check in checks:
        if not check.passed:
            return ScreenReport(STATUS_SCREEN_REJECTED, check.check_id, checks, check.message)
    return ScreenReport(STATUS_SCREEN_FEASIBLE, None, checks)
