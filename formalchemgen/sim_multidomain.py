"""Independent numerical checks for OER, reactor and NH3 mechanisms."""

import math
from dataclasses import replace
from fractions import Fraction

import numpy as np
from scipy.integrate import quad, solve_ivp
from scipy.optimize import brentq, root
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


def nh3_pr_reference(partial_bar, temperature=673., kij=(0., 0., 0.)):
    """Independent unshifted Z and log(phi) for an already certified single phase."""
    from .krawczyk_interval import TC, PC, OMEGA
    p = np.asarray(partial_bar, dtype=float)
    P = p.sum()
    y = p/P
    tc, pc, w = (np.asarray(v, dtype=float) for v in (TC, PC, OMEGA))
    kappa = .37464+1.54226*w-.26992*w*w
    u = np.sqrt(.45724/pc)*(tc/temperature)*abs(1+kappa*(1-np.sqrt(temperature/tc)))
    b = .07780*tc/(temperature*pc)
    ab, ac, bc = map(float, kij)
    C = np.outer(u, u)*(1-np.array(((0, ab, ac), (ab, 0, bc), (ac, bc, 0))))
    bm, am = b@y, y@C@y
    A, B = P*am, P*bm

    def cubic(z):
        return z**3-(1-B)*z**2+(A-3*B**2-2*B)*z-(A*B-B**2-B**3)

    Z = brentq(cubic, B, 2+abs(A)+3*B**2+B**3+abs(A*B)+2*B, xtol=1e-15)
    t = math.sqrt(2)
    L = math.log((Z+(1+t)*B)/(Z+(1-t)*B))
    logs = b/bm*(Z-1)-math.log(Z-B)-(2*C@y-am*b/bm)*P*L/(2*t*B)
    return Z, logs


def _thermal_reference(spec, p, start=(.3, 1e-5)):
    from .nh3_thermal_models import (
        ALTERNATING, ASSISTED, DIRECT, DISTAL, ELECTRIDE, PARALLEL, VACANCY, _SHOMATE, parent_kind,
    )
    kind = parent_kind(spec)
    rt = float(spec.T_temp*spec.R_gas)
    k = float(spec.A)*math.exp(-float(spec.Ea)/rt)
    if kind == PARALLEL:
        k += float(spec.A_parallel)*math.exp(-float(spec.Ea_parallel)/rt)
    phi = np.ones(3)
    if spec.use_pr:
        phi = np.exp(nh3_pr_reference(p, float(spec.T_temp), spec.kij)[1])
    fn, fh, fa = map(float, phi*p)
    s = math.sqrt(float(spec.K_H)*fh)
    a, b = float(spec.a_HH), float(spec.a_TS)
    metrics = {"fugacity_coeff_N2": float(phi[0])}
    if spec.vacancy_pinned:
        h, n, v = 0., 0., 1.
    else:
        if kind == ELECTRIDE:
            molecular = math.sqrt(float(spec.K_N)*fn)+float(spec.K_NH3)*fa
        elif kind == DISTAL:
            molecular = fn*(float(spec.K_N2)+float(spec.K_NNH)*math.sqrt(fh)+float(spec.K_NNH2)*fh)
        elif kind == ALTERNATING:
            molecular = float(spec.K_N2H2)*fn*fh
        else:
            molecular = 0.

        def vacant(h, n):
            return (1-h-n)/(1+molecular)

        def production(h, n):
            v = vacant(h, n)
            if kind == DISTAL:
                factor = float(spec.K_NNH2)*fh*v*h
            elif kind == ALTERNATING:
                factor = float(spec.K_N2H2)*fh*v*h*h
            elif kind == ASSISTED:
                factor = h*v
            else:
                factor = v*v
            return 2*k*fn*factor*math.exp(-b*h)

        if kind in (DIRECT, VACANCY, ELECTRIDE) or spec.weak_nitrogen:
            h = brentq(lambda h: h*math.exp(a*h)-s*vacant(h, 0), 0, 1, xtol=1e-15)
            n = 0.
        else:
            hyd = float(spec.A_hyd)*math.exp(-float(spec.Ea_hyd)/rt)

            def residual(x):
                h, n = x
                return h*math.exp(a*h)-s*vacant(h, n), n*(h+float(spec.c_g)*s)-production(h, n)/hyd

            sol = root(residual, start, tol=1e-12)
            if not sol.success or max(abs(sol.fun)) > 1e-10:
                raise ArithmeticError(f"surface root: {sol.message}")
            h, n = map(float, sol.x)
        v = vacant(h, n)
        metrics["theta_H"] = h
    if kind in (DIRECT, VACANCY):
        vacancy = float(spec.phi_V0) if spec.vacancy_pinned else 1/(1+fa/(float(spec.K_V)*fh**1.5))
        r = k*fn*vacancy**spec.vacancy_order*(math.sqrt(fh) if kind == VACANCY else 1)
        if not spec.vacancy_pinned:
            r *= (1-h)/(1+float(spec.K_NH3)*fa)
            metrics.update(tof_nh3=2*r, theta_NHx=float(spec.K_NH3)*fa*(1-h)/(1+float(spec.K_NH3)*fa))
            metrics["theta_N_total"] = metrics["theta_NHx"]
        exchange = float(spec.eta_esc)*r
        metrics.update(phi_V=vacancy, nier_zero_h2_rate=exchange,
                       lattice_n15_fraction=-float(spec.n15_feed)*math.expm1(-exchange*float(spec.exchange_time)))
    elif kind == ELECTRIDE:
        cage = float(spec.K_cage)*s/(1+float(spec.K_cage)*s)
        n = math.sqrt(float(spec.K_N)*fn)*v
        metrics.update(phi_H_minus=cage, theta_NHx=float(spec.K_NH3)*fa*v, theta_N_total=molecular*v,
                       tof_nh3=k*n*cage*h*h)
    else:
        rate = production(h, n)
        metrics.update(tof_nh3=rate, theta_N_total=n+molecular*v,
                       theta_NHx=n if kind in (DISTAL, ALTERNATING) else n/2 if kind == ASSISTED else 0.,
                       nier_zero_h2_rate=float(spec.eta_esc)*rate/2)
    metrics["theta_N"] = n
    if "tof_nh3" in metrics and fh > 0:
        # Independent floating ΔH and ΔS calculation using the source table.
        T = float(spec.T_temp)
        t = T/1000
        dh = ds = 0.
        for nu, table in _SHOMATE:
            row = next(values for lo, hi, values in table if lo <= T <= hi)
            A, B, C, D, E, F, G = map(float, row.split())
            dh += nu*1000*(A*t+B*t*t/2+C*t**3/3+D*t**4/4-E/t+F)
            ds += nu*(A*math.log(t)+B*t+C*t*t/2+D*t**3/3-E/(2*t*t)+G)
        kp = math.exp((ds-dh/T)/8.314462618)
        quotient = fa**2/(fn*fh**3)
        metrics.update(K_p=kp, reaction_quotient=quotient, beta_eq=quotient/kp,
                       forward_tof=metrics["tof_nh3"])
        metrics["tof_nh3"] *= 1-quotient/kp
    return metrics


def _electro_reference(spec):
    from .nh3_electro_models import ALLOY, ASSOCIATIVE, DISSOCIATIVE, _ALIASES
    kind = _ALIASES.get(spec.mechanism_kind, spec.mechanism_kind)
    aqueous = kind in (ASSOCIATIVE, DISSOCIATIVE)
    F, U = float(spec.F_faraday), float(spec.U)
    f = F/float(spec.R_gas*spec.T_temp)
    shift = -math.log(float(spec.a_Li))/f if kind == ALLOY else 0.
    eq = float(spec.E_N if aqueous else spec.U_eq_bulk)+shift
    k = float(spec.k_N)
    if kind == ALLOY:
        k = float(spec.k_alloy*spec.a_Li) if U < eq else 0.
    elif not aqueous and U > eq:
        k = 0.
    bv = math.exp(float(spec.alpha_N)*f*(eq-U))
    if aqueous:
        cleavage = k*float(spec.a_N2)
        clearance = k*float(spec.c_H)*bv
        if kind == DISSOCIATIVE:
            rate = 2/(1/cleavage+1/clearance) if clearance else 0.
        else:
            rate = 2*float(spec.a_N2)*clearance
        hydrogen = float(spec.k_H*spec.c_H)*math.exp(float(spec.alpha_H)*f*(float(spec.E_H)-U))
    else:
        n, h = float(spec.n_coeff*spec.a_N2), float(spec.h_coeff*spec.c_SEI)
        free = 1/(1+n+h)
        rate = 2*k*bv*(n*free)*float(spec.c_SEI)
        hydrogen = float(spec.k_H*spec.c_SEI)*(h*free)*math.exp(float(spec.alpha_H)*f*(eq-U))
    lih = 0. if aqueous else float(spec.r_LiH)
    loss = 0. if aqueous else float(spec.eta_loss)
    total = math.fsum((3*rate, 3*rate*loss, 2*hydrogen, 2*float(spec.lambda_LiH)*lih))
    moles = rate*float(spec.area*spec.duration)
    if not total:
        raise ArithmeticError("undefined FE at zero total current")
    metrics = dict(faradaic_efficiency=3*rate/total, j_nrr=3*F*rate,
                   j_her=2*F*hydrogen, j_lih=2*F*lih, j_total=F*total, j_loss=3*F*rate*loss,
                   nh3_yield_rate=rate, nh3_conc_ppb=moles*17.031e6/float(spec.solution_mass),
                   nh3_moles_nmol=moles*1e9)
    if hydrogen:
        metrics["selectivity_ratio"] = 3*rate/(2*hydrogen)
    if kind == ALLOY:
        metrics["underpotential_shift"] = shift
    if not aqueous:
        metrics.update(eta_loss=loss, f_loss=loss/(1+loss), fe_ceiling=1/(1+loss), r_loss=rate*loss)
    return metrics


def simulate_nh3_mechanism(graph, *, prediction_override=None, rhs_sign=1):
    """Compare a separate floating steady solve with the rational model enclosure."""
    from .nh3_thermal_models import evaluate_thermal
    from .nh3_electro_models import evaluate_electro
    _validate_options(rhs_sign, prediction_override)
    spec = graph.kinetic_spec
    thermal = spec.family == "nh3_thermal"
    exact = (evaluate_thermal if thermal else evaluate_electro)(graph)
    if exact.status != "certified":
        raise ArithmeticError(f"{exact.status}: {exact.reason}")
    if thermal:
        p = np.array([float(x)/1e5 for x in (spec.p_N2, spec.p_H2, spec.p_NH3)])
        metrics = _thermal_reference(spec, p)
        key = "tof_nh3" if "tof_nh3" in exact.observables else "nier_zero_h2_rate"
        if key == "nier_zero_h2_rate":
            metrics.pop("tof_nh3", None)
        nominal = metrics.get("theta_H", 0.), metrics[key]
        simplex = (0 <= nominal[0] <= 1 and 0 <= metrics["theta_N"] <= 1-nominal[0])
        if nominal[1] > 0:
            for i, name in ((0, "alpha_N2"), (1, "beta_H2"), (2, "gamma_NH3"), (1, "rho_NIER")):
                if name not in exact.observables:
                    continue
                observable = "forward_tof" if name == "rho_NIER" and key == "tof_nh3" else key
                logs = []
                for delta in (1e-5, -1e-5):
                    perturbed = p.copy()
                    perturbed[i] *= math.exp(delta)
                    logs.append(math.log(_thermal_reference(spec, perturbed)[observable]))
                metrics[name] = (logs[0]-logs[1])/2e-5
        if "kie_H2_D2" in exact.observables:
            other = replace(spec, K_H=spec.K_H/spec.K_H_over_K_D, Ea=spec.Ea+spec.zpe_shift,
                            Ea_parallel=spec.Ea_parallel+spec.zpe_shift)
            metrics["kie_H2_D2"] = nominal[1]/_thermal_reference(other, p)[key]
    else:
        metrics = _electro_reference(spec)
        nominal = metrics["faradaic_efficiency"], metrics["j_nrr"]
        simplex = 0 <= nominal[0] <= 1 and nominal[1] >= 0
    predictions = prediction_override or nominal
    errors = []
    for name, x in exact.observables.items():
        if name == "theta_vac":
            continue
        ref = metrics[name]
        tol = 1e-8 if name in ("alpha_N2", "beta_H2", "gamma_NH3", "rho_NIER") else 1e-12*(1+abs(ref))
        if not float(x.lower)-tol <= ref <= float(x.upper)+tol:
            errors.append(name)
    checks = (
        _check(CHECK_SIM_ANALYTIC_ANCHOR, not errors, "Independent NH3 calculation.", mismatches=errors),
        _check(CHECK_SIM_SIMPLEX_INVARIANCE, simplex and rhs_sign == 1, "Physical coverage or FE range."),
        _check(CHECK_SIM_STEADY_STATE_MISMATCH, np.allclose(nominal, predictions, rtol=1e-8, atol=1e-12),
               "Reference coverage and rate or FE and current."),
    )
    return _result(checks, predictions, 0., 0., (), metrics)
