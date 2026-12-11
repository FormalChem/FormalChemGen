"""Independent numerical checks for the OER cycle and catalytic reactor train."""

import math
from dataclasses import replace
from fractions import Fraction

import numpy as np
from scipy.integrate import quad, solve_ivp
from scipy.optimize import brentq
from scipy.sparse import diags

from .schema import (
    CHECK_SIM_ANALYTIC_ANCHOR, CHECK_SIM_MULTI_INIT_CONVERGENCE,
    CHECK_SIM_SIMPLEX_INVARIANCE, CHECK_SIM_STEADY_STATE_MISMATCH,
    STATUS_SIM_PASSED, STATUS_SIM_REJECTED, CheckResult, MechanismGraph,
    OERKineticSpec, ReactorKineticSpec, SimulationResult, SimulationTrajectoryResult,
)


_OER_STARTS = ((0.70, 0.10, 0.10, 0.10), (0.10, 0.40, 0.30, 0.20),
               (0.10, 0.10, 0.20, 0.60))


def _check(check_id, passed, message, **details):
    return CheckResult(check_id, bool(passed), message,
                       tuple((key, str(value)) for key, value in details.items()))


def _result(checks, predictions, gamma, t_end, trajectories, metrics):
    failed = next((c.check_id for c in checks if not c.passed), None)
    return SimulationResult(STATUS_SIM_PASSED if failed is None else STATUS_SIM_REJECTED,
                            failed, checks, *predictions, gamma, t_end, tuple(trajectories),
                            tuple(metrics.items()))


def _validate_options(rhs_sign, prediction_override):
    if rhs_sign not in (-1, 1):
        raise ValueError("rhs_sign must be +1 or -1")
    if prediction_override is not None and (
        len(prediction_override) != 2 or not all(map(math.isfinite, prediction_override))
    ):
        raise ValueError("prediction_override must contain two finite values")


def _oer_anchor(spec):
    eq = spec.nernst_potential()
    pi_eq, flux_eq, _, _ = spec.analytic_steady(eq)
    applied = eq + 0.10
    step = 1e-5
    current = spec.analytic_steady(applied)[2]
    slope = (spec.analytic_steady(applied + step)[2]
             - spec.analytic_steady(applied - step)[2]) / (2 * step)

    # At each temperature's own Nernst potential the BV factors are unity.
    hot = replace(spec, T_temp=spec.T_temp + 20)
    cold_rates = spec.effective_rates(eq)
    hot_rates = hot.effective_rates(hot.nernst_potential())
    increasing = all(warm > cold for barriers, before, after in
                     zip((spec.Ea_fwd, spec.Ea_rev), cold_rates, hot_rates)
                     for barrier, cold, warm in zip(barriers, before, after) if barrier > 0)
    passed = (abs(flux_eq) < 1e-12 and abs(math.fsum(pi_eq) - 1) <= 1e-12
              and current > 0 and slope > 0 and increasing)
    return _check(CHECK_SIM_ANALYTIC_ANCHOR, passed, "Equilibrium, anodic and Arrhenius response.",
                  equilibrium_flux=flux_eq, equilibrium_sum=math.fsum(pi_eq),
                  anodic_current=current, current_slope=slope, arrhenius_increase=increasing)


def _simplex_exit(t, y):
    return min(y) + 1e-9


_simplex_exit.terminal = True
_simplex_exit.direction = -1


def simulate_oer_mechanism(
    graph: MechanismGraph, *, e_app_override: Fraction | float | None = None,
    prediction_override: tuple[float, float] | None = None, rhs_sign: int = 1,
) -> SimulationResult:
    """Validate all four coverages and current. Override targets are (pi_0, current_4e).

    The scalar predictions carry (pi_0, current_4e). The legacy trajectory slots
    for vacancy and adsorbate hold vac and OH, respectively.
    """
    spec = graph.kinetic_spec
    if not isinstance(spec, OERKineticSpec):
        raise ValueError("Expected an OER surface mechanism")
    _validate_options(rhs_sign, prediction_override)
    anchor = _oer_anchor(spec)
    pi, flux, current, _ = spec.analytic_steady(e_app_override)
    target = np.array(pi)
    current_pred = current
    if prediction_override is not None:
        target[0], current_pred = prediction_override

    # The field is linear: its values on the basis vectors are the exact Jacobian columns.
    matrix = np.column_stack([spec.surface_rhs_4d(e, e_app_override=e_app_override,
                                                  rhs_sign=rhs_sign) for e in np.eye(4)])
    # Express the same full Jacobian in coordinates (vac, OH, O, total).
    # d(total)/dt = 0 exactly; otherwise roundoff on fast rates can move its
    # zero eigenvalue above the absolute cutoff and mask the relaxation rate.
    conserved_matrix = np.zeros_like(matrix)
    conserved_matrix[:3, :3] = matrix[:3, :3] - matrix[:3, 3:4]
    conserved_matrix[:3, 3] = matrix[:3, 3]
    eigenvalues = np.linalg.eigvals(conserved_matrix)
    gamma = min((float(abs(v.real)) for v in eigenvalues if abs(v) > 1e-12), default=0.0)
    t_end = min(max(50.0 / gamma, 10.0), 1e4) if gamma >= 1e-6 else 0.0
    metrics = {f"pi_{i}": value for i, value in enumerate(pi)}
    metrics.update(net_flux=flux, current_4e=current, overpotential_V=spec.overpotential(e_app_override),
                   gamma_eig=gamma)
    problems = {}
    trajectories = []
    ends = []
    steady_matches = []

    def rhs(t, y):
        return matrix @ y

    if not t_end:
        problems["gamma_eig"] = f"{gamma} below 1e-6; integration skipped"
    for index, start in enumerate(_OER_STARTS if t_end else ()):
        nfev = njev = 0
        for attempt, (rtol, atol) in enumerate(((1e-9, 1e-12), (1e-12, 1e-14))):
            try:
                sol = solve_ivp(rhs, (0, t_end), start, method="Radau", jac=matrix,
                                events=_simplex_exit, rtol=rtol, atol=atol)
            except (ArithmeticError, ValueError) as exc:
                if attempt:
                    problems[f"trajectory_{index}"] = str(exc)
                continue
            nfev += sol.nfev
            njev += sol.njev
            end = sol.y[:, -1]
            measured = spec.net_current(end, e_app_override=e_app_override)
            errors = abs(end - target)
            current_error = abs(measured - current_pred)
            matches = (np.all(errors <= 1e-6 + 1e-6 * abs(target))
                       and current_error <= 1e-6 + 1e-6 * abs(current_pred))
            minimum = float(sol.y.min())
            mass_error = float(abs(sol.y.sum(axis=0) - 1).max())
            simplex = minimum >= 0 and mass_error <= 1e-9
            if not attempt and sol.status != 1 and (sol.status != 0 or not (simplex and matches)):
                continue
            if sol.status != 0:
                problems[f"trajectory_{index}"] = sol.message
            ends.append(end)
            steady_matches.append(matches)
            trajectories.append(SimulationTrajectoryResult(
                start[1], float(end[0]), float(end[1]), minimum, mass_error,
                float(errors.max()), float(current_error), nfev, njev, bool(attempt),
            ))
            if index == 1:
                metrics["current_num"] = measured
            break

    complete = len(ends) == len(_OER_STARTS) and not problems
    spread = float(np.ptp(ends, axis=0).max()) if complete else None
    checks = (
        anchor,
        _check(CHECK_SIM_SIMPLEX_INVARIANCE, complete and all(
            tr.min_coverage >= 0 and tr.max_simplex_sum_err <= 1e-9 for tr in trajectories
        ), "Four-state trajectory completion and simplex bounds.", **problems),
        _check(CHECK_SIM_STEADY_STATE_MISMATCH, complete and all(steady_matches),
               "Terminal four-state coverage and current errors."),
        _check(CHECK_SIM_MULTI_INIT_CONVERGENCE, complete and spread <= 1e-6,
               "Maximum pairwise difference over all four terminal coverages.", max_difference=spread),
    )
    return _result(checks, (float(target[0]), current_pred), gamma, t_end, trajectories, metrics)


def _semenov(spec, metrics):
    psi = float(spec.semenov_psi)
    regime = metrics["thermal_regime"]

    def residual(theta):
        return psi * math.exp(theta) - theta

    if regime == "safe":
        if psi <= 0 or residual(1) >= 0:
            return False
        root = brentq(residual, 0.0, 1.0)
        metrics["semenov_theta_lo"] = root
        delta = min(1e-4, 0.5 * root, 0.5 * (1.0 - root))
        left, right = residual(root - delta), residual(root + delta)
        metrics["semenov_residual_left"] = left
        metrics["semenov_residual_right"] = right
        return (0 < root < 1 and abs(residual(root)) < 1e-10
                and left > 0 > right)
    if regime == "critical":
        return (abs(residual(1)) < 1e-10
                and min(map(residual, np.linspace(0, 2, 201)[1:-1])) >= -1e-10)
    # At theta=1 the equivalent residual psi - theta*exp(-theta) is minimal.
    # The original residual has minimum 1 + log(psi) at theta=-log(psi).
    return regime == "runaway" and residual(1) > 0 and 1 + math.log(psi) > 0


def _adsorption_simplex(spec, coverages, rhs_sign):
    # First-order desorption sets the time unit. Test the stationary balance and
    # inward field at every simplex vertex (sufficient for this linear field).
    a, i = float(spec.K_A * spec.p_A), float(spec.K_I * spec.p_I)
    field = rhs_sign * np.array([[-1, 0, a], [0, -1, i], [1, 1, -(a + i)]])
    boundary = ~np.eye(3, dtype=bool)
    return (min(coverages) >= 0 and abs(math.fsum(coverages) - 1) <= 1e-9
            and np.all(field[boundary] >= 0) and np.allclose(field.sum(axis=0), 0, atol=1e-9)
            and np.allclose(field @ coverages, 0, atol=1e-9))


def _cstr_transients(stages, tau, k_eff, outlet):
    dilution = stages / tau
    gamma = dilution + k_eff
    # Each stage relaxes at gamma, while propagation through the train takes O(N/gamma).
    t_end = (50.0 + 2 * stages) / gamma
    matrix = diags([np.full(stages, -gamma), np.full(stages - 1, dilution)],
                   [0, -1], shape=(stages, stages), format="csc")

    def rhs(t, y):
        rates = matrix @ y
        rates[0] += dilution
        return rates

    ends = []
    for start in (0.0, 0.5, 1.0):
        sol = solve_ivp(rhs, (0, t_end), np.full(stages, start), method="Radau", jac=matrix,
                        rtol=1e-9, atol=1e-12)
        if sol.status == 0:
            ends.append(float(sol.y[-1, -1]))
    spread = max(ends) - min(ends) if ends else None
    passed = (len(ends) == 3 and spread < 1e-6
              and max(abs(c - outlet) for c in ends) < 1e-6)
    check = _check(CHECK_SIM_MULTI_INIT_CONVERGENCE, passed, "Three transient CSTR outlet concentrations.",
                   terminal_outlets=ends, target_outlet=outlet, max_difference=spread)
    return check, gamma, t_end


def simulate_reactor_mechanism(
    graph: MechanismGraph, *, prediction_override: tuple[float, float] | None = None,
    rhs_sign: int = 1,
) -> SimulationResult:
    """Validate predicted PFR and N-CSTR space times, surface balance and thermal regime.

    The two legacy scalar prediction slots carry the PFR and N-CSTR times in that order.
    """
    spec = graph.kinetic_spec
    if not isinstance(spec, ReactorKineticSpec):
        raise ValueError("Expected a catalytic reactor mechanism")
    _validate_options(rhs_sign, prediction_override)
    metrics = spec.analytic_metrics()
    pfr, ncstr = metrics["tau_pfr"], metrics["tau_ncstr"]
    predictions = prediction_override if prediction_override is not None else (pfr, ncstr)
    pfr_pred, ncstr_pred = predictions
    theta = (metrics["theta_A"], metrics["theta_I"], metrics["theta_vac"])
    anchor = _check(CHECK_SIM_ANALYTIC_ANCHOR,
                    sum(theta[:2]) < 1 and abs(math.fsum(theta) - 1) <= 1e-12
                    and 0 < metrics["k_surf"] < float(spec.A0) and pfr < ncstr,
                    "Competitive adsorption, Arrhenius bound and space-time ordering.")
    surface_ok = _adsorption_simplex(spec, theta, rhs_sign)
    thermal_ok = _semenov(spec, metrics)
    simplex = _check(CHECK_SIM_SIMPLEX_INVARIANCE, surface_ok and thermal_ok,
                     "Adsorption simplex and Semenov thermal balance.",
                     thermal_regime=metrics.pop("thermal_regime"), thermal_ok=thermal_ok,
                     surface_ok=surface_ok)

    k_eff = metrics["k_eff"]
    outlet = float(1 - spec.conversion_X)
    stages = spec.n_cstr_stages
    tau_quad, _ = quad(lambda c: 1.0 / (k_eff * c), outlet, 1.0)

    def cstr_outlet(tau):
        c = 1.0
        for _ in range(stages):
            c /= 1.0 + k_eff * tau / stages
        return c

    c = cstr_outlet(ncstr)
    predicted_outlet = cstr_outlet(ncstr_pred) if ncstr_pred > 0 else None
    steady = _check(CHECK_SIM_STEADY_STATE_MISMATCH,
                    pfr_pred > 0 and predicted_outlet is not None and abs(predicted_outlet - outlet) < 1e-6
                    and abs(c - outlet) < 1e-6 and abs(ncstr_pred - ncstr) <= 1e-6 * (1 + abs(ncstr))
                    and all(abs(tau_quad - t) <= 1e-6 * (1 + abs(t)) for t in (pfr, pfr_pred)),
                    "PFR quadrature and N-CSTR outlet recurrence.", tau_quad=tau_quad,
                    terminal_outlet=c, predicted_outlet=predicted_outlet)
    convergence, gamma, t_end = _cstr_transients(stages, ncstr, k_eff, outlet)
    return _result((anchor, simplex, steady, convergence), predictions, gamma, t_end, (), metrics)
