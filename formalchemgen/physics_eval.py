"""Point evaluations of typed chemical DAGs and terminal SI objectives.

Kernels take (inputs, parameters) mappings and return a mapping of output names.
Profile laws use their analytic solutions under the catalog assumptions. These
numerical predictions do not certify the assumptions or replace Lean proofs.
"""
from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from functools import partial
import math
from typing import Any, Literal

from . import ir
from .canonical import frozen_items
from .units import DIM_ACTION, DIM_ENTROPY, DIM_MOLAR_CHARGE, DIM_MOLAR_ENTROPY, DIM_RECIPROCAL_AMOUNT


DEFAULT_CONSTANTS = {
    "R": 8.314462618, "F": 96485.33212, "k_B": 1.380649e-23,
    "h": 6.62607015e-34, "N_A": 6.02214076e23,
}
_CONSTANT_DIMENSIONS = {
    "R": DIM_MOLAR_ENTROPY, "F": DIM_MOLAR_CHARGE, "k_B": DIM_ENTROPY,
    "h": DIM_ACTION, "N_A": DIM_RECIPROCAL_AMOUNT,
}
DEFAULT_PORT_VALUES = {
    "temperature": 298.15, "viscosity": 1e-3, "radius": 1e-8, "thickness": 1e-5,
    "area": 1e-4, "diffusivity": 1e-9, "concentration": 1., "concentration_drop": 1.,
    "concentration_gradient": 1e5, "mass_transfer_conductance": 1e-12,
    "left": 1., "right": .1, "x": 5e-6, "molar_flux": 1e-4,
    "heat_capacity_rate": 100., "Th": 350., "Tc": 300., "normalized_reaction_rate": .1,
    "time": 10., "rate": .1, "rate_constant": .1, "activity": .5, "activity_ratio": .5,
    "Q": 1., "K": 1., "coverage": .5, "stoichiometry": 1., "amount": 1.,
    "standard_chemical_potential": 1e3, "reaction_enthalpy": 4e4, "reaction_gibbs": -1e4,
    "pressure": 1e5, "partial_pressure": 1e5, "saturation_pressure": 1e5,
    "adsorption_rate": 1e-6, "vacant_fraction": .5, "adsorption_enthalpy": -2e4,
    "interaction_parameter": 1., "potential": .5, "standard_potential": .5,
    "equilibrium_potential": .5, "applied_potential": .6, "overpotential": .1,
    "barrier": 5e4, "activation_barrier": 5e4, "alpha": .5, "transfer_coefficient": .5,
    "tafel_slope": .118, "qR": 1e-10, "qP": 2e-10, "ionic_strength": 1.,
    "zp": 1., "zm": -1., "stoichiometric_count": 1., "activity_coefficient": math.exp(-.037),
    "site_count": 2., "binding_coefficient": 1., "anisotropy": .3, "free": .1, "bound": .35,
    "lifetime": 4e-9, "correlation_time": 2e-9, "angle": .5, "characteristic_temperature": 400.,
    "dissociation_constant": 1e-5, "h": 1e-7, "radiation_activity": 1.,
    "decay_constant": math.log(2) / (5730 * 365.25 * 86400),
    "reaction_constant": 1., "substituent_constant": .2, "kx": .1 * 10**.2,
    "b": .0114, "rotational_constant": 1e-22, "quantum_number": 1.,
    "atom_count": DEFAULT_CONSTANTS["N_A"], "step_count": 100., "step_length": 1e-9,
    "step_time": 5e-10,
}

# A, k and kappa have different dimensions across catalog entries.
_PARAMETER_DEFAULTS = {
    **DEFAULT_CONSTANTS, "k": DEFAULT_CONSTANTS["k_B"], "kB": DEFAULT_CONSTANTS["k_B"],
    "planck": DEFAULT_CONSTANTS["h"], "n": 1., "trans": 1., "A": 1e12, "B": 1e-8,
    "P": 1e5, "pRef": 1e5, "U": 500., "i0": 1e-3, "I0": 1., "K": 1.,
    "s": 2., "beta1": 1., "initial_activity": 1.,
}
_LOCAL_DEFAULTS = {
    ("stokes_einstein", "kappa"): 1e-5, ("collins_kimball", "kappa"): 1e-3,
    ("marcus_barrier", "k"): 1e25, ("debye_huckel", "A"): .037,
    ("co2_forcing", "c"): .0171, ("exchanger_lmtd", "A"): 1.,
}


def _series(x, p):
    film, particle = x["film"], x["particle"]
    interface = x["feed"] / (1 + particle / film)
    return {"uptake": particle * interface, "interface": interface}


def _capture(x, p):
    return {"conductance": 4 * math.pi * x["radius"] * x["diffusivity"]}


def _collins_kimball(x, p):
    # kappa is a velocity. The surface conductance is 4 pi r² kappa.
    kr = p["kappa"] * x["radius"]
    return {"conductance": _capture(x, p)["conductance"] * kr / (x["diffusivity"] + kr)}


def _exchanger(x, p):
    # Th and Tc denote the two profile values at area coordinate zero.
    # The countercurrent gap evolves exponentially over the exchanger.
    ua = p["U"] * x["A"]
    z = ua * (1 / x["Cc"] - 1 / x["Ch"])
    mean_gap = (x["Th"] - x["Tc"]) * (math.expm1(z) / z if z else 1.)
    return {"duty": ua * mean_gap}


def _equilibrium(x, p):
    nu, mu, a = x["nu"], x["mu0"], x["a"]
    standard = math.fsum(v * u for v, u in zip(nu, mu, strict=True))
    log_q = math.fsum(v * math.log(t) for v, t in zip(nu, a, strict=True))
    rt = p["R"] * x["T"]
    return {"Q": math.exp(log_q), "K": math.exp(-standard / rt), "deltaG": standard + rt * log_q}


def _raoult(x, p):
    # Component zero is the selected species. A scalar amount gives a pure phase.
    fraction = x["N"][0] / math.fsum(x["N"])
    return {"partial_pressure": fraction * x["pStar"][0], "mole_fraction": fraction}


def _henry(x, p):
    h = p["pRef"] * math.exp((x["liq"] - x["gas"]) / (p["R"] * x["temperature"]))
    return {"pressure": h * x["activity"], "H": h}


def _log_slopes(symbol):
    def evaluate(x, p):
        h = x["H"] / p["R"]
        return {f"dlog{symbol}_dT": h / x["T"]**2, f"dlog{symbol}_dinvT": -h}
    return evaluate


def _arrhenius(x, p):
    return p["A"] * math.exp(-x["barrier"] / (p["R"] * x["temperature"]))


def _eyring(x, p):
    t = x["temperature"]
    return {"rate": p["trans"] * p["kB"] * t / p["planck"] * math.exp(-x["barrier"] / (p["R"] * t))}


def _tafel_current(x, p):
    # Net Butler–Volmer current, retaining the reverse branch near equilibrium.
    y = p["F"] * x["eta"] / (p["R"] * x["temperature"])
    return {"current": p["i0"] * (math.expm1(x["alpha"] * y) - math.expm1((x["alpha"] - 1) * y))}


def _marcus(x, p):
    energy = .5 * p["k"] * (x["qP"] - x["qR"])**2
    return {"lambda": energy, "barrier": (energy + x["dG0"])**2 / (4 * energy)}


def _debye_huckel(x, p):
    if not math.isclose(x["np"] * x["zp"], -x["nm"] * x["zm"]):
        raise ValueError("ionic stoichiometry violates electroneutrality")
    return {"log_gamma": p["A"] * x["zp"] * x["zm"] * math.sqrt(x["I"])}


def _occupancy(z):
    return z / (1 + z)


def _langmuir_pressure(x, p):
    k = x["ka"] / x["kd"]
    return {"coverage": _occupancy(k * x["p"]), "K": k}


def _surface_energy(x, p):
    k = p["B"] * math.exp(-x["Hads"] / (p["R"] * x["temperature"]))
    return {"apparent_energy": x["Ea"] + x["Hads"] / (1 + k * x["p"])}


def _adair(x, p):
    n, beta, a = x["n"], x["beta"], x["activity"]
    if not n.is_integer():
        raise ValueError("expected a natural site count")
    if isinstance(beta, float):
        # Independent identical sites, beta_i = choose(n,i) beta^i.
        return {"coverage": _occupancy(beta * a)}
    if len(beta) != n + 1 or beta[0] != 1 or beta[-1] <= 0:
        raise ValueError("expected beta[0..n] with beta[0]=1 and beta[n]>0")
    weights = [b * a**i for i, b in enumerate(beta)]
    return {"coverage": math.fsum(i * w for i, w in enumerate(weights)) / (n * math.fsum(weights))}


def _adair_two(x, p):
    a = x["activity"]
    one, two = p["beta1"] * a, (p["s"] * a)**2
    return {"coverage": (.5 * one + two) / (1 + one + two)}


def _einstein_capacity(x, p):
    z = x["theta"] / x["temperature"]
    factor = (z / math.expm1(-z))**2 * math.exp(-z)
    return {"capacity": 3 * DEFAULT_CONSTANTS["R"] * factor}


BUILTIN_SEMANTICS = {
    "builtin:stokes_einstein": lambda x, p: {
        "diffusivity": p["k"] * x["temperature"] / (6 * math.pi * x["viscosity"] * x["radius"])},
    "builtin:membrane_conductance": lambda x, p: {
        "conductance": x["diffusivity"] * x["area"] / x["thickness"]},
    "builtin:smoluchowski": _capture,
    "builtin:collins_kimball": _collins_kimball,
    "builtin:series_uptake": _series,
    "builtin:fick_slab_flux": lambda x, p: {"flux": x["diffusivity"] * x["drop"] / x["thickness"]},
    "builtin:fick_film_law": lambda x, p: {"flux": x["diffusivity"] * (x["left"] - x["right"]) / x["L"]},
    "builtin:exchanger_lmtd": _exchanger,
    # A scalar normalized rate denotes a constant concentration profile for r.
    "builtin:pfr_conversion": lambda x, p: {"residence_time": x["conversion"] / x["r"]},
    "builtin:chemical_equilibrium": _equilibrium,
    "builtin:van_t_hoff": _log_slopes("K"),
    "builtin:clausius_clapeyron": _log_slopes("p"),
    "builtin:raoult": _raoult,
    "builtin:henry": _henry,
    "builtin:nernst": lambda x, p: {
        "potential": x["E0"] - p["R"] * x["T"] * math.log(x["Q"]) / (p["n"] * p["F"])},
    "builtin:tafel_slope": lambda x, p: {
        "slope": math.log(10) * p["R"] * x["temperature"] / (x["alpha"] * p["F"])},
    "builtin:tafel_activation_barrier": lambda x, p: {
        "barrier": x["intrinsic"] - math.log(10) * p["R"] * x["temperature"]
                   * (x["applied"] - x["equilibrium"]) / x["slope"]},
    "builtin:tafel_current": _tafel_current,
    "builtin:marcus_barrier": _marcus,
    "builtin:debye_huckel": _debye_huckel,
    "builtin:eyring": _eyring,
    "builtin:arrhenius": lambda x, p: {"rate": _arrhenius(x, p)},
    "builtin:arrhenius_temperature_derivative": lambda x, p: {
        "derivative": _arrhenius(x, p) * x["barrier"] / (p["R"] * x["temperature"]**2)},
    "builtin:first_order_decay": lambda x, p: {
        "activity": p["initial_activity"] * math.exp(-x["rate"] * x["time"])},
    "builtin:langmuir_activity": lambda x, p: {"coverage": _occupancy(p["K"] * x["activity"])},
    "builtin:langmuir_pressure": _langmuir_pressure,
    "builtin:fowler_guggenheim": lambda x, p: {
        "log_activity": math.log(x["coverage"]) - math.log1p(-x["coverage"]) + x["a"] * x["coverage"]},
    "builtin:surface_apparent_energy": _surface_energy,
    "builtin:adair_1site": lambda x, p: {"coverage": _occupancy(p["s"] * x["activity"])},
    "builtin:adair_2site": _adair_two,
    "builtin:adair_binding": _adair,
    "builtin:soleillet_perrin": lambda x, p: {"r0": (3 * math.cos(x["beta"])**2 - 1) / 5},
    "builtin:perrin": lambda x, p: {"anisotropy": x["r0"] / (1 + x["tau"] / x["theta"])},
    "builtin:perrin_mixture": lambda x, p: {
        "anisotropy": x["free"] + x["coverage"] * (x["bound"] - x["free"])},
    "builtin:co2_forcing": lambda x, p: {"forcing": 5.35 * math.log(x["c"] / x["b"])},
    "builtin:henderson_hasselbalch": lambda x, p: {"pH": -math.log10(x["h"])},
    "builtin:radiocarbon_half_life": lambda x, p: {"time": math.log(2) / x["lam"]},
    "builtin:hammett": lambda x, p: {"log_ratio": x["rho"] * x["sigma"]},
    "builtin:einstein_heat_capacity": _einstein_capacity,
    "builtin:dulong_petit": lambda x, p: {"capacity": 3 * DEFAULT_CONSTANTS["R"]},
    "builtin:rotational_spacing": lambda x, p: {"spacing": 2 * x["B"]},
    "builtin:equipartition_crystal": lambda x, p: {"capacity": 3 * x["N"] * p["k"]},
    "builtin:random_walk_diffusion": lambda x, p: {
        "msd": x["n"] * x["a"]**2, "diffusivity": x["a"]**2 / (2 * x["tau"])},
}


def _checked(name, value, bounds):
    if isinstance(value, bool):
        raise ValueError(f"{name} must be numeric")
    number = float(value)
    # LinearBound takes exact rationals. Preserve decimal endpoints such as 0.4.
    if not math.isfinite(number) or not bounds.contains(Fraction(str(number))):
        raise ValueError(f"{name}={value!r} outside {bounds}")
    return number


def _input(port, value):
    vector = port.carrier == "species_vector"
    if (vector or port.carrier == "site_sequence") and isinstance(value, (tuple, list)):
        if not value:
            raise ValueError(f"empty {port.name}")
        return tuple(_checked(port.name, v, port.bounds) for v in value)
    number = _checked(port.name, value, port.bounds)
    return (number,) if vector else number


def _node_inputs(node, morphism, driven, point, assigned, allow_defaults, missing, fallbacks):
    """Resolve external inputs separately so an upstream failure cannot hide missing roots."""
    def resolve(name, port=None):
        kind = port.quantity_kind if port is not None else None
        key = f"{node}.{name}"
        for values, field in ((point, key), (assigned, key), (assigned, name),
                              (assigned, kind), (point, name), (point, kind)):
            if field is not None and field in values:
                return values[field]
        # The h port of Henderson–Hasselbalch is a dimensionless proton activity.
        if name in DEFAULT_CONSTANTS and (port is None or port.dimension == _CONSTANT_DIMENSIONS[name]):
            return DEFAULT_CONSTANTS[name]
        if allow_defaults:
            value = _LOCAL_DEFAULTS.get((morphism.morphism_id, name))
            if value is None:
                value = (_PARAMETER_DEFAULTS.get(name) if kind is None else
                         DEFAULT_PORT_VALUES.get(name, DEFAULT_PORT_VALUES.get(kind)))
            if value is not None:
                fallbacks.append((key, kind or name, float(value)))
                return value
        if port is None or port.required:
            missing.append(key)
        return absent

    absent = object()
    inputs = {p.name: v for p in morphism.inputs if p.name not in driven
              and (v := resolve(p.name, p)) is not absent}
    params = {s.parameter: resolve(s.parameter) for s in morphism.parameters}
    return inputs, params


def _evaluate_node(morphism, kernel, raw, parameters):
    inputs = {p.name: _input(p, raw[p.name]) for p in morphism.inputs if p.name in raw}
    params = {s.parameter: _checked(s.parameter, parameters[s.parameter], ir.LinearBound(s.lower, s.upper))
              for s in morphism.parameters}
    # Calibration bounds can be closed while the theorem requires strict
    # positivity or a joint inequality, e.g. beta1 < 2*s.
    for constraint in morphism.constraints:
        if constraint.kind == "affine_le" and all(k in params for k, _ in constraint.terms):
            lhs = sum(w * Fraction(str(params[k])) for k, w in constraint.terms)
            if lhs > constraint.rhs or constraint.strict and lhs == constraint.rhs:
                raise ValueError(constraint.constraint_id)

    outputs = kernel(inputs, params)
    expected = {p.name for p in morphism.outputs}
    if not isinstance(outputs, Mapping) or set(outputs) != expected:
        raise ValueError(f"expected output ports {sorted(expected)}")
    return {p.name: _checked(p.name, outputs[p.name], p.bounds) for p in morphism.outputs}


def evaluate_system_physics(system: ir.ComposedSystem, operating_point: Mapping[str, float] | None = None,
                            *, extra_semantics: Mapping[str, Callable] | None = None,
                            allow_default_ports: bool = False) -> dict[str, Any]:
    """Evaluate each node once. Only unconsumed outputs enter the two indexes.

    Extra kernels override builtins by semantics_ref. Scalar species inputs
    represent one component. Species vectors and Adair coefficients can also
    be supplied as sequences. A missing upstream value blocks its consumers.
    Only physical constants are implicit. Opting into illustrative defaults
    records each resolved port or parameter in default_fallbacks_used.
    """
    if type(allow_default_ports) is not bool:
        raise ValueError("allow_default_ports must be a boolean")
    missing_inputs, fallbacks = [], []
    nodes = dict(system.nodes)
    point, assigned = operating_point or {}, dict(system.parameter_values)
    incoming = {node: {} for node in nodes}
    outgoing = defaultdict(list)
    consumed = set()
    violations, missing, blocked = [], [], []
    outputs, terminal = {}, {}
    quantities, names = defaultdict(list), defaultdict(list)

    sources = {(n, p.name): p for n, m in system.nodes for p in m.outputs}
    targets = {(n, p.name): p for n, m in system.nodes for p in m.inputs}
    for wire in system.wires:
        src, dst = wire.source_node, wire.target_node
        source = src, wire.source_port
        output, port = sources.get(source), targets.get((dst, wire.target_port))
        if output is None or port is None or wire.target_port in incoming[dst]:
            violations.append(f"invalid or multiply driven wire: {wire}")
            continue
        if (output.dimension != port.dimension or output.quantity_kind != port.quantity_kind
                or output.carrier != port.carrier or wire.carrier != port.carrier):
            violations.append(f"incompatible wire: {wire}")
        incoming[dst][wire.target_port] = source
        outgoing[src].append(dst)
        consumed.add(source)

    degree = {node: len(drivers) for node, drivers in incoming.items()}
    ready = deque(node for node in nodes if not degree[node])
    order = []
    while ready:
        node = ready.popleft()
        order.append(node)
        for dst in outgoing[node]:
            degree[dst] -= 1
            if degree[dst] == 0:
                ready.append(dst)

    cycle = len(order) != len(nodes)
    if not cycle and not violations:
        for node in order:
            morphism = nodes[node]
            ref = morphism.semantics_ref or f"builtin:{morphism.morphism_id}"
            kernel = (extra_semantics or {}).get(ref, BUILTIN_SEMANTICS.get(ref))
            before = len(missing_inputs)
            inputs, params = _node_inputs(node, morphism, incoming[node], point, assigned,
                                          allow_default_ports, missing_inputs, fallbacks)
            if kernel is None:
                missing.append(node)
            if len(missing_inputs) > before or any(src not in outputs for src, _ in incoming[node].values()):
                blocked.append(node)
                continue
            if kernel is None:
                continue
            inputs.update({key: outputs[src][port] for key, (src, port) in incoming[node].items()})
            try:
                values = _evaluate_node(morphism, kernel, inputs, params)
            except (ArithmeticError, ValueError, KeyError, TypeError) as exc:
                violations.append(f"{node}: {exc}")
                continue
            outputs[node] = values
            for port in morphism.outputs:
                if (node, port.name) not in consumed:
                    value = values[port.name]
                    terminal[f"{node}.{port.name}"] = value
                    quantities[port.quantity_kind].append(value)
                    names[port.name].append(value)

    status = ("cycle_unsupported" if cycle else "blocked" if missing_inputs else "domain_violation" if violations
              else "partial" if missing else "ok")
    return {"status": status, "node_outputs": outputs, "terminal_outputs": terminal,
            "by_quantity": dict(quantities), "by_port_name": dict(names),
            "covered_nodes": len(outputs), "total_nodes": len(nodes), "missing_semantics": missing,
            "missing_inputs": tuple(missing_inputs), "default_fallbacks_used": tuple(fallbacks),
            "blocked_nodes": blocked, "domain_violations": violations}


_Direction = Literal["maximize", "minimize"]


@dataclass(frozen=True)
class ObjectiveSpec:
    quantity: str
    direction: _Direction = "maximize"
    target: float | None = None
    name: str | None = None

    def __post_init__(self):
        if (not isinstance(self.quantity, str) or not self.quantity.strip()
                or self.direction not in ("maximize", "minimize")
                or self.name is not None and (not isinstance(self.name, str) or not self.name.strip())):
            raise ValueError("invalid objective")
        if self.target is not None:
            if not math.isfinite(self.target):
                raise ValueError("expected a finite target")
            object.__setattr__(self, "direction", "minimize")

    @property
    def key(self):
        return self.name or self.quantity


def parse_objective_spec(text: str) -> ObjectiveSpec:
    """Parse quantity:maximize, port:minimize or node.port:target=number."""
    if not isinstance(text, str):
        raise ValueError("expected an objective string")
    quantity, _, action = text.partition(":")
    parts = quantity.split(".")
    if len(parts) > 2 or not all(part.isidentifier() for part in parts):
        raise ValueError(f"invalid objective quantity: {quantity!r}")
    if action in ("maximize", "minimize"):
        return ObjectiveSpec(quantity, action)
    if action.startswith("target="):
        number = action[len("target="):]
        if number and all(c in "0123456789+-.eE" for c in number):
            return ObjectiveSpec(quantity, target=float(number))
    raise ValueError(f"invalid objective: {text!r}")


# Outside the finite binary64 range. These are ranking bounds, never readings.
_MISSING = Fraction(10**310)


def _rational(value):
    exact = Fraction(value)
    limited = exact.limit_denominator(10**9)
    if math.isclose(limited, value, rel_tol=1e-12):
        return limited
    # Rounding 1e-18 mol/s directly makes every nanoparticle score zero.
    # Limit the mantissa instead and restore SI units before comparison.
    scale = 10**max(0, -math.floor(math.log10(abs(value))))
    return (exact * scale).limit_denominator(10**9) / scale


def _score(result, spec):
    key = spec.quantity
    if key in result["terminal_outputs"]:
        values = [result["terminal_outputs"][key]]
    else:
        values = result["by_port_name"].get(key) or result["by_quantity"].get(key)
    if not values:
        return None
    if spec.target is not None:
        return min(abs(v - spec.target) for v in values)
    return max(values) if spec.direction == "maximize" else min(values)


class PhysicsEvaluator:
    """Rank the best matching terminal for each objective.

    Coverage counts distinct domains, as in StructuralEvaluator. When optimizing
    physical coverage itself this secondary metric is named domain_coverage.
    Missing objectives receive a worst-case bound and a diagnostic check.
    """
    def __init__(self, objectives: Sequence[ObjectiveSpec], operating_point: Mapping[str, float] | None = None,
                 *, include_complexity: bool = True, include_coverage: bool = True,
                 allow_default_ports: bool = False, require_all_objectives: bool = False,
                 extra_semantics: Mapping[str, Callable] | None = None):
        self.objectives = tuple(objectives)
        self.operating_point = dict(operating_point or {})
        self.extra_semantics = dict(extra_semantics or {})
        self.allow_default_ports = allow_default_ports
        self.require_all_objectives = require_all_objectives
        directions = [(spec.key, spec.direction) for spec in self.objectives]
        self._coverage = "domain_coverage" if any(k == "coverage" for k, _ in directions) else "coverage"
        directions.append(("objective_matched", "maximize"))
        if include_complexity:
            directions.append(("complexity", "minimize"))
        if include_coverage:
            directions.append((self._coverage, "maximize"))
        frozen_items(directions)  # Reject duplicate objective names before discovery.
        self._directions = tuple(directions)
        self.include_coverage = include_coverage
        self.include_complexity = include_complexity

    def objective_directions(self) -> tuple[tuple[str, _Direction], ...]:
        return self._directions

    def evaluate(self, system: ir.ComposedSystem) -> ir.EvaluationResult:
        result = evaluate_system_physics(system, self.operating_point, extra_semantics=self.extra_semantics,
                                         allow_default_ports=self.allow_default_ports)
        evaluation = partial(ir.EvaluationResult, missing_inputs=result["missing_inputs"],
                             default_fallbacks_used=result["default_fallbacks_used"])
        if result["status"] == "blocked":
            reason = "Missing inputs: " + ", ".join(result["missing_inputs"])
            return evaluation("blocked", checks=(ir.CheckResult(ir.CHECK_EVAL, False, reason),))
        if result["status"] == "cycle_unsupported" or result["domain_violations"]:
            reason = "; ".join(result["domain_violations"]) or result["status"]
            return evaluation(ir.STATUS_EVAL_FAILED, checks=(ir.CheckResult(ir.CHECK_EVAL, False, reason),))

        values, missing = {}, []
        for spec in self.objectives:
            score = _score(result, spec)
            if score is None:
                missing.append(spec.key)
                values[spec.key] = -_MISSING if spec.direction == "maximize" else _MISSING
            elif not math.isfinite(score):
                return evaluation(ir.STATUS_EVAL_FAILED)
            else:
                values[spec.key] = _rational(score)
        values["objective_matched"] = Fraction(len(self.objectives) - len(missing))
        if self.include_complexity:
            values["complexity"] = Fraction(len(system.nodes) + len(system.wires))
        if self.include_coverage:
            values[self._coverage] = Fraction(len({m.domain_tag for _, m in system.nodes}))
        checks = ()
        if missing:
            message = "Missing terminal objectives: " + ", ".join(missing)
            if not self.require_all_objectives:
                message += " (worst-case ranking bounds)"
            checks = (ir.CheckResult(ir.CHECK_EVAL, False, message),)
            if self.require_all_objectives:
                return evaluation(ir.STATUS_EVAL_FAILED, checks=checks,
                                  objectives={"objective_matched": values["objective_matched"]})
        return evaluation(ir.STATUS_EVAL_PASSED, objectives=values, checks=checks)
