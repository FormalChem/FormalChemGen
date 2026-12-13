"""Propagate parameter boxes and observable discrepancy through kinetic models."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from fractions import Fraction
from math import inf, isfinite, nextafter, prod
from typing import Literal

from .intervals import (
    RatInterval, _binary_exponent, exp_interval, exp_rat_bounds, log_interval, outward_round,
)
from .schema import (
    DIMENSIONLESS, ELECTRIC_POTENTIAL, FIRST_ORDER_RATE, OPERATING_CONDITION_PARAMS, TIME_DIM,
    KineticModelSpec, MechanismGraph, SimulationResult, _Canonical, _fraction, _require_text,
    dimension_to_si_unit, frozen_items,
)


@dataclass(frozen=True, slots=True)
class ParameterIntervalSpec(_Canonical):
    parameter: str
    lower: Fraction
    upper: Fraction
    unit: str
    basis: Literal["literature", "fitted", "assumed"]
    provenance: str

    def __post_init__(self):
        _require_text(self.parameter, self.unit, self.provenance)
        iv = RatInterval(self.lower, self.upper)
        object.__setattr__(self, "lower", iv.lower)
        object.__setattr__(self, "upper", iv.upper)
        if self.basis not in ("literature", "fitted", "assumed"):
            raise ValueError("unknown parameter basis")


@dataclass(frozen=True, slots=True)
class ModelDiscrepancySpec(_Canonical):
    delta_bound: Fraction
    delta_semantics: Literal["observable_residual", "vector_field_bound"]
    delta_space: Literal["linear", "log"]
    observable_quantity: str
    observable_unit: str
    domain_note: str
    initial_bound_d0: Fraction | None = None
    trajectory_bound_dX: Fraction | None = None
    input_bound_dU: Fraction | None = None
    lipschitz_Lx: Fraction | None = None
    lipschitz_Lu: Fraction | None = None

    def __post_init__(self):
        _require_text(self.observable_quantity, self.observable_unit, self.domain_note)
        object.__setattr__(self, "delta_bound", _fraction(self.delta_bound))
        if self.delta_bound < 0 or self.delta_space not in ("linear", "log"):
            raise ValueError("invalid discrepancy magnitude or space")
        if self.delta_semantics not in ("observable_residual", "vector_field_bound"):
            raise ValueError("unknown discrepancy semantics")
        vector = self.delta_semantics == "vector_field_bound"
        for name in ("initial_bound_d0", "trajectory_bound_dX", "input_bound_dU",
                     "lipschitz_Lx", "lipschitz_Lu"):
            value = getattr(self, name)
            if vector != (value is not None):
                raise ValueError(f"{name} must be supplied exactly for vector_field_bound")
            if value is not None:
                value = _fraction(value)
                if value < 0:
                    raise ValueError(f"{name} must be nonnegative")
                object.__setattr__(self, name, value)


@dataclass(frozen=True, slots=True)
class IntervalPrediction(_Canonical):
    observable_quantity: str
    observable_unit: str
    operating_condition: tuple[tuple[str, RatInterval], ...]
    model_lower: Fraction
    model_upper: Fraction
    total_lower: Fraction
    total_upper: Fraction
    delta_bound: Fraction
    delta_semantics: str
    delta_space: str
    parameter_box_width: Fraction
    discrepancy_width_increment: Fraction

    def __post_init__(self):
        conditions = frozen_items(self.operating_condition)
        if any(not isinstance(iv, RatInterval) for _, iv in conditions):
            raise TypeError("operating conditions require rational intervals")
        object.__setattr__(self, "operating_condition", conditions)
        for name in ("model_lower", "model_upper", "total_lower", "total_upper", "delta_bound",
                     "parameter_box_width", "discrepancy_width_increment"):
            object.__setattr__(self, name, _fraction(getattr(self, name)))
        if self.model_lower > self.model_upper:
            raise ValueError("model_lower cannot exceed model_upper")
        if self.total_lower > self.model_lower or self.total_upper < self.model_upper:
            raise ValueError("total envelope must enclose the model envelope")
        if self.delta_bound < 0 or self.parameter_box_width < 0 or self.discrepancy_width_increment < 0:
            raise ValueError("delta bound and interval widths must be nonnegative")


_ZERO = RatInterval.from_point(0)
_ONE = RatInterval.from_point(1)
_FOUR = RatInterval.from_point(4)

# Both electrochemical observables count electron transfers per site per time.
_OBSERVABLES = {
    "her_surface": {"net_current": FIRST_ORDER_RATE, "theta_H": DIMENSIONLESS},
    "oer_surface": {"oer_current": FIRST_ORDER_RATE, "overpotential": ELECTRIC_POTENTIAL},
    "catalytic_reactor": {"k_eff": FIRST_ORDER_RATE, "tau_pfr": TIME_DIM, "tau_ncstr": TIME_DIM,
                          "thermal_margin": DIMENSIONLESS, "theta_A": DIMENSIONLESS},
}

NH3_OBSERVABLE_UNITS = {
    "nh3_thermal": {
        "tof_nh3": "s^-1", "alpha_N2": "1", "beta_H2": "1", "gamma_NH3": "1", "rho_NIER": "1",
        "K_p": "bar^-2", "reaction_quotient": "bar^-2", "beta_eq": "1",
        "kie_H2_D2": "1", "theta_N_total": "1", "theta_NHx": "1", "theta_H": "1",
        "nier_zero_h2_rate": "s^-1", "lattice_n15_fraction": "1", "fugacity_coeff_N2": "1",
        "phi_V": "1", "phi_H_minus": "1",
    },
    "nh3_electro": {
        "faradaic_efficiency": "1", "j_nrr": "A*m^-2", "j_her": "A*m^-2", "j_lih": "A*m^-2",
        "j_total": "A*m^-2", "j_loss": "A*m^-2", "selectivity_ratio": "1",
        "nh3_yield_rate": "mol*m^-2*s^-1", "nh3_conc_ppb": "ppb", "nh3_moles_nmol": "nmol",
        "underpotential_shift": "V", "eta_loss": "1", "f_loss": "1", "fe_ceiling": "1",
        "r_loss": "mol*m^-2*s^-1",
    },
}


def apply_discrepancy(
    model_iv: RatInterval, discrepancy: ModelDiscrepancySpec | None,
) -> tuple[RatInterval, Fraction]:
    if discrepancy is None or not discrepancy.delta_bound:
        return model_iv, Fraction(0)
    delta = discrepancy.delta_bound
    if discrepancy.delta_space == "linear":
        total = model_iv + RatInterval(-delta, delta)
    else:
        if model_iv.lower <= 0:
            raise ValueError("log discrepancy requires a strictly positive model interval")
        factor = RatInterval(exp_rat_bounds(-delta).lower, exp_rat_bounds(delta).upper)
        total = outward_round(model_iv * factor)
    return total, total.width - model_iv.width


def _positive_exp(exponent: RatInterval) -> RatInterval:
    if exponent.upper < 0:
        return _ONE / exp_interval(-exponent)
    rates = exp_interval(exponent)
    if rates.lower > 0:
        return rates
    # A fixed output grid can touch zero. Retain positivity before division
    # using the reciprocal of the certified bound on the opposite exponent.
    return RatInterval(1 / exp_rat_bounds(-exponent.lower).upper, rates.upper)


def _dyadic_enclosure(iv: RatInterval) -> RatInterval:
    """Round outward on a binary grid with at least 40 significant bits."""
    nonzero = [abs(x) for x in (iv.lower, iv.upper) if x]
    if not nonzero:
        return iv
    grid_bits = max(0, 39 - _binary_exponent(min(nonzero)))
    return outward_round(iv, 1 << grid_bits)


def _her(spec: KineticModelSpec, box: dict[str, RatInterval], observable: str) -> RatInterval:
    drive = -box["f_factor"] * box["eta"]

    def bv(enabled, forward, reverse, alpha):
        if not enabled:
            return _ZERO, _ZERO
        k = box[forward] * _positive_exp(box[alpha] * drive)
        km = box[reverse] * _positive_exp((box[alpha] - _ONE) * drive) if spec.reversible else _ZERO
        return k, km

    kv, kmv = bv(spec.has_volmer, "kV0", "kmV0", "alpha_V")
    kh, kmh = bv(spec.has_heyrovsky, "kH0", "kmH0", "alpha_H")
    kt = box["kT"] if spec.has_tafel else _ZERO
    kmt = box["kmT"] if spec.has_tafel and spec.reversible else _ZERO
    gain, loss = kv + kmh, kmv + kh
    if gain.lower + loss.lower + kt.lower + kmt.lower == 0:
        raise ValueError("HER parameter box admits a surface with no isolated steady coverage")

    def bracket(gain_rate, loss_rate, tafel, reverse_tafel):
        def residual(h):
            vac = 1 - h
            return gain_rate * vac - loss_rate * h - 2 * tafel * h**2 + 2 * reverse_tafel * vac**2

        lo, hi = Fraction(0), Fraction(1)
        for _ in range(60):
            mid = (lo + hi) / 2
            if residual(mid) >= 0:
                lo = mid
            else:
                hi = mid
        if residual(lo) < 0 or residual(hi) > 0:
            raise ArithmeticError("HER bisection failed to bracket the steady coverage")
        return RatInterval(lo, hi)

    lower = bracket(gain.lower, loss.upper, kt.upper, kmt.lower)
    upper = bracket(gain.upper, loss.lower, kt.lower, kmt.upper)
    # Enclose the coverage before computing the opposing currents. A small
    # change of coverage can dominate their difference near equilibrium.
    h = _dyadic_enclosure(RatInterval(lower.lower, upper.upper))
    if observable == "theta_H":
        return h
    vac = _ONE - h
    return (kv * vac - kmv * h) + (kh * h - kmh * vac)


def _oer(box: dict[str, RatInterval], explicit: set[str], observable: str) -> RatInterval:
    def axis(name, size=4):
        return [box[f"{name}_{i}"] for i in range(size)]

    af, ef, ar, er = axis("A_fwd"), axis("Ea_fwd"), axis("A_rev", 3), axis("Ea_rev", 3)
    ar_last = prod(af, start=_ONE) / prod(ar, start=_ONE)
    er_last = sum(ef, _ZERO) - sum(er, _ZERO)
    for name, derived in (("A_rev_3", ar_last), ("Ea_rev_3", er_last)):
        given = box[name]
        if derived.lower <= 0 or (name in explicit and
                                   (given.lower > derived.lower or given.upper < derived.upper)):
            raise ValueError("OER parameter box violates Wegscheider manifold closure")
    ar.append(ar_last)
    er.append(er_last)

    if box["n_electrons"] != _FOUR:
        raise ValueError("OER interval propagation requires n_electrons == 4")
    rt = box["R_gas"] * box["T_temp"]
    faraday = box["F_faraday"]
    equilibrium = box["E0"] - rt / (_FOUR * faraday) * log_interval(box["Q_quotient"])
    eta = box["E_app"] - equilibrium
    if observable == "overpotential":
        return eta
    drive = faraday * eta / rt
    u, v = [], []
    for i, alpha in enumerate(axis("alpha")):
        u.append(af[i] * _positive_exp(-ef[i] / rt + alpha * drive))
        v.append(ar[i] * _positive_exp(-er[i] / rt - (_ONE - alpha) * drive))

    denominator = _ZERO
    for i in range(4):
        j, k, m = (i + 1) % 4, (i + 2) % 4, (i + 3) % 4
        denominator += (u[j] * u[k] * u[m] + v[i] * u[k] * u[m]
                        + v[i] * v[j] * u[m] + v[i] * v[j] * v[k])
    if eta.lower >= 0:
        difference = prod(u, start=_ONE) * (_ONE - exp_interval(-_FOUR * drive))
    elif eta.upper <= 0:
        difference = -prod(v, start=_ONE) * (_ONE - exp_interval(_FOUR * drive))
    else:
        difference = prod(u, start=_ONE) - prod(v, start=_ONE)
    return _FOUR * difference / denominator


def _reactor(box: dict[str, RatInterval], observable: str) -> RatInterval:
    if observable == "thermal_margin":
        return exp_interval(RatInterval(-1, -1)) - box["semenov_psi"]
    ads_a = box["K_A"] * box["p_A"]
    denominator = _ONE + ads_a + box["K_I"] * box["p_I"]
    if observable == "theta_A":
        return ads_a / denominator
    k_surf = box["A0"] * _positive_exp(-box["Ea"] / (box["R_gas"] * box["T_temp"]))
    k_eff = k_surf * box["K_A"] * box["p_ref"] / denominator
    if observable == "k_eff":
        return k_eff
    log_ratio = -log_interval(_ONE - box["conversion_X"])
    if observable == "tau_pfr":
        return log_ratio / k_eff
    stages = box["n_cstr_stages"]
    return stages * (exp_interval(log_ratio / stages) - _ONE) / k_eff


def predict_interval(
    graph: MechanismGraph, *, param_intervals: Iterable[ParameterIntervalSpec] = (),
    operating_conditions: Mapping[str, RatInterval | Fraction | int] | None = None,
    discrepancy: ModelDiscrepancySpec | None = None, observable: str | None = None,
) -> IntervalPrediction:
    spec = graph.kinetic_spec
    family = spec.family
    nh3 = family in NH3_OBSERVABLE_UNITS
    dimensions = NH3_OBSERVABLE_UNITS[family] if nh3 else _OBSERVABLES[family]
    if observable is None and getattr(spec, "vacancy_pinned", False):
        observable = "nier_zero_h2_rate"
    observable = next(iter(dimensions)) if observable is None else observable
    if observable not in dimensions:
        raise ValueError(f"unknown observable for {family}: {observable}")
    unit = dimensions[observable] if nh3 else dimension_to_si_unit(dimensions[observable])
    if discrepancy and (discrepancy.observable_quantity, discrepancy.observable_unit) != (observable, unit):
        raise ValueError("discrepancy quantity and unit must match the prediction")

    conditions = OPERATING_CONDITION_PARAMS[family]
    explicit = dict(frozen_items((p.parameter, RatInterval(p.lower, p.upper)) for p in param_intervals))
    for name, value in frozen_items(operating_conditions or ()):
        if name not in conditions or name in explicit:
            raise ValueError(f"unknown or duplicate operating condition: {name}")
        explicit[name] = value if isinstance(value, RatInterval) else RatInterval.from_point(value)
    box = {name: RatInterval.from_point(value) for name, value in graph.param_map().items()}
    if explicit.keys() - box.keys():
        raise ValueError(f"unknown parameters: {sorted(explicit.keys() - box.keys())}")
    box.update(explicit)
    bounds = graph.bound_map()
    for name, iv in box.items():
        bound = bounds[name]
        if not (bound.contains(iv.lower) and bound.contains(iv.upper)):
            raise ValueError(f"{name} is outside its physical parameter domain")
        if name == "n_cstr_stages" and (iv.lower.denominator != 1 or iv.upper.denominator != 1):
            raise ValueError("stage counts require integer endpoints")

    if nh3:
        from .nh3_thermal_models import evaluate_thermal
        from .nh3_electro_models import evaluate_electro
        evaluate = evaluate_thermal if family == "nh3_thermal" else evaluate_electro
        result = evaluate(graph, box)
        if result.status != "certified":
            raise ArithmeticError(f"{result.status}: {result.reason}")
        if observable not in result.observables:
            raise ValueError(f"{observable} undefined for {spec.mechanism_kind} at these conditions")
        value = result.observables[observable]
        model = RatInterval(value.lower, value.upper)
    elif family == "her_surface":
        model = _her(spec, box, observable)
    elif family == "oer_surface":
        model = _oer(box, set(explicit), observable)
    else:
        model = _reactor(box, observable)
    # A non-dyadic rational singleton need not contain its binary simulation
    # value. Use a deterministic reporting grid independent of the simulation.
    if not nh3:
        model = _dyadic_enclosure(model)
    total, increment = apply_discrepancy(model, discrepancy)
    return IntervalPrediction(
        observable, unit, tuple((key, box[key]) for key in conditions),
        model.lower, model.upper, total.lower, total.upper,
        discrepancy.delta_bound if discrepancy else Fraction(0),
        discrepancy.delta_semantics if discrepancy else "observable_residual",
        discrepancy.delta_space if discrepancy else "linear", model.width, increment,
    )


def check_interval_encloses_nominal(
    graph: MechanismGraph, prediction: IntervalPrediction, sim_result: SimulationResult | None = None,
) -> bool:
    """Check the graph at its nominal conditions, or a supplied simulation result."""
    if sim_result is None:
        from .simulate import simulate_mechanism
        sim_result = simulate_mechanism(graph)
    observable = prediction.observable_quantity
    if observable in ("net_current", "oer_current", "tau_ncstr"):
        value = sim_result.predicted_current
    elif observable in ("theta_H", "tau_pfr"):
        value = sim_result.predicted_theta_h
    else:
        key = "overpotential_V" if observable == "overpotential" else observable
        value = dict(sim_result.extra_metrics)[key]
    if not isfinite(value):
        return False
    if graph.kinetic_spec.family in NH3_OBSERVABLE_UNITS:
        # A closed rational singleton such as 25/27 has no binary64 member.
        # Compare only the floating simulation on its own outward-rounded grid.
        # The rational prediction used for disjointness remains untouched.
        lo, hi = float(prediction.model_lower), float(prediction.model_upper)
        if lo > prediction.model_lower:
            lo = nextafter(lo, -inf)
        if hi < prediction.model_upper:
            hi = nextafter(hi, inf)
        return lo <= value <= hi
    return prediction.model_lower <= Fraction(value) <= prediction.model_upper
