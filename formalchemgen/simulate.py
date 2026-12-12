"""Numerical mechanism validation and electrochemical polarization sweeps."""

from dataclasses import replace
from fractions import Fraction
from math import isfinite

from scipy.integrate import solve_ivp

from .sim_multidomain import simulate_nh3_mechanism, simulate_oer_mechanism, simulate_reactor_mechanism
from formalchemgen.schema import (
    CHECK_SIM_ANALYTIC_ANCHOR,
    CHECK_SIM_MULTI_INIT_CONVERGENCE,
    CHECK_SIM_SIMPLEX_INVARIANCE,
    CHECK_SIM_STEADY_STATE_MISMATCH,
    STATUS_SIM_PASSED,
    STATUS_SIM_REJECTED,
    CheckResult,
    KineticModelSpec,
    MechanismGraph,
    SimulationResult,
    SimulationTrajectoryResult,
)


_HER_STARTS = (0.05, 0.50, 0.95)
_HER_ETAS = (Fraction(0), Fraction(-5, 100), Fraction(-1, 10), Fraction(-2, 10), Fraction(-3, 10))


def check_analytic_anchors() -> CheckResult:
    """Check the limiting root, detailed balance and response to cathodic drive."""
    equilibrium = KineticModelSpec(
        family="her_surface", has_volmer=True, has_heyrovsky=True, has_tafel=True,
        kV0=2, kmV0=1, kH0=1, kmH0=2, kT=1, kmT=4,
        alpha_V=Fraction(1, 2), alpha_H=Fraction(1, 2), f_factor=Fraction(3892, 100), eta=0,
    )
    limiting = replace(equilibrium, has_heyrovsky=False, kV0=1, kmV0=0, kmT=0)
    asymmetric = replace(equilibrium, has_tafel=False, alpha_V=Fraction(7, 20))
    eta1, eta2 = Fraction(-5, 100), Fraction(-1, 10)

    h_lim, _, _ = limiting.analytic_steady()
    h_eq, i_eq, _ = equilibrium.analytic_steady()
    _, i1, _ = equilibrium.analytic_steady(eta1)
    _, i2, _ = equilibrium.analytic_steady(eta2)
    slope = (i2 - i1) / float(eta2 - eta1)
    h_shift = asymmetric.analytic_steady(eta2)[0] - asymmetric.analytic_steady()[0]

    passed = (abs(h_lim - 0.5) < 1e-14 and abs(h_eq - 2 / 3) < 1e-14
              and abs(i_eq) < 1e-14 and i2 > i_eq and slope < 0 and abs(h_shift) > 1e-2)
    return CheckResult(
        CHECK_SIM_ANALYTIC_ANCHOR, passed, "Limiting root, equilibrium and cathodic response.",
        (("limiting_theta_h", str(h_lim)), ("equilibrium_theta_h", str(h_eq)),
         ("equilibrium_current", str(i_eq)), ("cathodic_current", str(i2)),
         ("current_slope", str(slope)), ("asymmetric_theta_shift", str(h_shift))),
    )


def _simplex_exit(t, y):
    return min(y) + 1e-9


_simplex_exit.terminal = True
_simplex_exit.direction = -1


def _steady_matches(trajectory, theta_pred, current_pred):
    return (trajectory.steady_theta_err <= 1e-6 + 1e-6 * abs(theta_pred)
            and trajectory.steady_current_err <= 1e-6 + 1e-6 * abs(current_pred))


def simulate_mechanism(
    graph: MechanismGraph, *, eta_override: Fraction | None = None,
    prediction_override: tuple[float, float] | None = None, rhs_sign: int = 1,
    initial_coverages: tuple[float, ...] = _HER_STARTS,
    e_app_override: Fraction | float | None = None,
) -> SimulationResult:
    """Validate the graph at the given overpotential or OER applied potential."""
    spec = graph.kinetic_spec
    if spec.family != "her_surface" and initial_coverages != _HER_STARTS:
        raise ValueError("initial_coverages is a HER option")
    if spec.family in ("nh3_thermal", "nh3_electro"):
        if eta_override is not None or e_app_override is not None:
            raise ValueError("Use the NH3 kinetic specification for operating conditions")
        return simulate_nh3_mechanism(graph, prediction_override=prediction_override, rhs_sign=rhs_sign)
    if spec.family == "oer_surface":
        if eta_override is not None:
            if e_app_override is not None:
                raise ValueError("Specify one of eta_override and e_app_override")
            e_app_override = spec.nernst_potential() + float(eta_override)
        return simulate_oer_mechanism(graph, e_app_override=e_app_override,
                                      prediction_override=prediction_override, rhs_sign=rhs_sign)
    if e_app_override is not None:
        raise ValueError("e_app_override requires an OER mechanism")
    if spec.family == "catalytic_reactor":
        if eta_override is not None:
            raise ValueError("A reactor has no electrochemical potential")
        return simulate_reactor_mechanism(graph, prediction_override=prediction_override, rhs_sign=rhs_sign)
    if spec.family != "her_surface":
        raise ValueError(f"Unsupported kinetic family: {spec.family}")
    if rhs_sign not in (-1, 1):
        raise ValueError("rhs_sign must be +1 or -1")
    h_pred, i_pred, gamma = spec.analytic_steady(eta_override)
    if prediction_override is not None:
        h_pred, i_pred = prediction_override
    if not all(map(isfinite, (h_pred, i_pred, gamma, *initial_coverages))):
        raise ValueError("simulation inputs and predictions must be finite")

    anchor = check_analytic_anchors()
    trajectories = []
    problems = []
    t_end = 0.0
    if gamma < 1e-6:
        problems.append(("gamma_est", f"{gamma} below 1e-6; integration skipped"))
    else:
        t_end = min(max(50.0 / gamma, 10.0), 1e4)
        kv, kmv, kh, kmh, kt, kmt = spec.effective_rates(eta_override)

        def rhs(t, y):
            return spec.surface_rhs_2d(y[0], y[1], eta_override=eta_override, rhs_sign=rhs_sign)

        def jac(t, y):
            # Partial derivatives of the occupied-site RHS with the two states independent.
            d_vac = rhs_sign * (kv + kmh + 4 * kmt * y[0])
            d_h = -rhs_sign * (kmv + kh + 4 * kt * y[1])
            return ((-d_vac, -d_h), (d_vac, d_h))

        for index, h0 in enumerate(initial_coverages):
            nfev = njev = 0
            for attempt, (rtol, atol) in enumerate(((1e-9, 1e-12), (1e-12, 1e-14))):
                try:
                    sol = solve_ivp(rhs, (0.0, t_end), (1.0 - h0, h0), method="Radau",
                                    jac=jac, events=_simplex_exit, rtol=rtol, atol=atol)
                except (ValueError, ArithmeticError) as exc:
                    problems.append((f"trajectory_{index}", str(exc)))
                    break
                nfev += sol.nfev
                njev += sol.njev
                vac, h = map(float, sol.y[:, -1])
                current = spec.net_current(vac, h, eta_override=eta_override)
                trajectory = SimulationTrajectoryResult(
                    initial_theta_h=h0, final_theta_vac=vac, final_theta_h=h,
                    min_coverage=float(sol.y.min()),
                    max_simplex_sum_err=float(abs(sol.y.sum(axis=0) - 1.0).max()),
                    steady_theta_err=abs(h - h_pred), steady_current_err=abs(current - i_pred),
                    nfev=nfev, njev=njev, tightened_retry=bool(attempt),
                )
                if sol.status != 0:
                    problems.append((f"trajectory_{index}", sol.message))
                simplex_ok = (sol.status == 0 and trajectory.min_coverage >= -1e-9
                              and trajectory.max_simplex_sum_err <= 1e-9)
                if attempt or not simplex_ok or _steady_matches(trajectory, h_pred, i_pred):
                    trajectories.append(trajectory)
                    break

    complete = bool(trajectories) and len(trajectories) == len(initial_coverages) and not problems
    simplex = complete and all(tr.min_coverage >= -1e-9 and tr.max_simplex_sum_err <= 1e-9
                               for tr in trajectories)
    steady = complete and all(_steady_matches(tr, h_pred, i_pred) for tr in trajectories)
    spread = None
    if complete and len(set(initial_coverages)) >= 2:
        vacs = [tr.final_theta_vac for tr in trajectories]
        hs = [tr.final_theta_h for tr in trajectories]
        spread = max(max(vacs) - min(vacs), max(hs) - min(hs))
    checks = (
        anchor,
        CheckResult(CHECK_SIM_SIMPLEX_INVARIANCE, simplex, "Trajectory completion and simplex bounds.",
                    tuple(problems)),
        CheckResult(CHECK_SIM_STEADY_STATE_MISMATCH, steady, "Terminal coverage and current errors."),
        CheckResult(CHECK_SIM_MULTI_INIT_CONVERGENCE, spread is not None and spread <= 1e-6,
                    "Maximum pairwise terminal coverage difference.",
                    (("max_difference", str(spread)),)),
    )
    first_failure = next((check.check_id for check in checks if not check.passed), None)
    return SimulationResult(STATUS_SIM_PASSED if first_failure is None else STATUS_SIM_REJECTED,
                            first_failure, checks, h_pred, i_pred, gamma, t_end, tuple(trajectories))


def polarization_sweep(
    graph: MechanismGraph,
    etas: tuple[Fraction, ...] | None = None, *,
    e_apps: tuple[Fraction | float, ...] | None = None,
) -> list[dict[str, float]]:
    """Sweep overpotentials, or supply absolute applied potentials with e_apps for OER."""
    spec = graph.kinetic_spec
    if spec.family == "oer_surface":
        if etas is not None and e_apps is not None:
            raise ValueError("Specify one of etas and e_apps")
        if e_apps is None:
            eq = spec.nernst_potential()
            offsets = (0.0, 0.05, 0.10, 0.20, 0.30) if etas is None else etas
            e_apps = tuple(eq + float(eta) for eta in offsets)
        rows = []
        for applied in e_apps:
            result = simulate_mechanism(graph, e_app_override=applied)
            if result.status != STATUS_SIM_PASSED:
                raise ValueError(f"polarization sweep rejected at E_app={applied}: {result.failed_check_id}")
            metrics = dict(result.extra_metrics)
            rows.append({"E_app_V": float(applied), "eta_V": metrics["overpotential_V"],
                         "current_pred": result.predicted_current, "current_num": metrics["current_num"],
                         "steady_err": result.trajectories[1].steady_theta_err})
        return rows
    if spec.family != "her_surface" or e_apps is not None:
        raise ValueError("Use etas for HER or e_apps for OER polarization sweeps")
    if etas is None:
        etas = _HER_ETAS
    rows = []
    for eta in etas:
        result = simulate_mechanism(graph, eta_override=eta)
        if result.status != STATUS_SIM_PASSED:
            raise ValueError(f"polarization sweep rejected at eta={eta}: {result.failed_check_id}")
        trajectory = result.trajectories[1]
        current = graph.kinetic_spec.net_current(trajectory.final_theta_vac, trajectory.final_theta_h,
                                                 eta_override=eta)
        rows.append({
            "eta_V": float(eta), "theta_h_pred": result.predicted_theta_h,
            "theta_h_num": trajectory.final_theta_h, "current_pred": result.predicted_current,
            "current_num": current, "steady_err": trajectory.steady_theta_err,
        })
    return rows
