"""NH3 OED v3 design records and numerical reductions for calibrated measurements."""

from fractions import Fraction as Q
from math import expm1, fsum, isclose, isfinite, log, sqrt
from statistics import NormalDist, fmean, variance

import numpy as np
from scipy.stats import t as student_t

from .krawczyk_interval import log_positive, mid, solve_frumkin, sqrt_interval
from .nh3_thermal_models import equilibrium_kp as shomate_kp

__all__ = ["build_protocols", "estimate_ru", "estimate_mvk", "isotope_balance",
           "finite_inventory", "estimate_exchange", "exchange_comparison", "eta_critical", "electron_ledger",
           "planar_duration"]

_BAR = 100_000
_T = Q("673.15")
_Z = 1.96  # pointwise two-sided 95% planning convention of the NH3 designs
_RU_H2 = (5000, 8000, 12500, 20000)
_RU_Q_MAX = 0.02
_N_MAX, _H_MAX = 0.0095, 0.191
_MVK_H2 = (250000, 306250, 400000)
_MVK_GAP, _MODEL_ALLOWANCE = 1 / 2, 0.05
_MVK_SIGMA_I = (_MVK_GAP / 2 - _MODEL_ALLOWANCE) / _Z
_MVK_SE_MAX = _MVK_SIGMA_I * log(_MVK_H2[-1] / _MVK_H2[0]) / sqrt(2)
_F0 = (0.00337, 0.00422)
_ESCAPE = (0.8, 0.9)
_R, _F = 8.314462618, 96485.33212


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _array(values, shape):
    x = np.asarray(values, dtype=float)
    _require(x.shape == shape and np.isfinite(x).all(), f"expected finite array of shape {shape}")
    return x


def _covariance(values, n):
    cov = _array(values, (n, n))
    _require(np.allclose(cov, cov.T, atol=0, rtol=1e-10), "asymmetric covariance")
    # The ledger mixes C and mol. A tolerance on the largest raw eigenvalue
    # could mask a negative variance or impossible covariance in the mol block.
    var = np.diag(cov)
    _require(np.all(var >= 0) and not np.any(cov[var == 0]), "invalid marginal variance")
    if np.any(var):
        sd = np.sqrt(var[var > 0])
        corr = cov[np.ix_(var > 0, var > 0)] / np.outer(sd, sd)
        _require(np.linalg.eigvalsh(corr)[0] >= -1e-12, "covariance must be positive semidefinite")
    return cov


def _time(t):
    t = _array(t, (len(t),))
    _require(len(t) >= 2 and t[0] >= 0 and np.all(np.diff(t) > 0), "invalid sampling times")
    return t


def _integral(t, y):
    return np.cumsum(np.diff(t) * (y[1:] + y[:-1]) / 2)


def _ci(value, se, z=_Z):
    return [float(value - z * se), float(value + z * se)]


def _ru_df(terms, counts):
    """Welch–Satterthwaite df for independent contributions to slope variance."""
    total = fsum(terms)
    return 1 / fsum((v/total)**2 / (n-1) for v, n in zip(terms, counts, strict=True)) if total else None


def estimate_ru(net_rates, bed_q_over_kp, theta_n_upper95, theta_h, *, log_sigma_floor=0.):
    """Four independent replicate series in increasing H2 order, lengths may differ.

    Rates are empty-bed subtracted. Use measured per-point or per-replicate
    Q/Kp. Optional calibrated log-rate noise floors are per reading.
    """
    _require(len(net_rates) == len(bed_q_over_kp) == 4 and 0 <= log_sigma_floor < np.inf,
             "need four pressure points and a finite noise floor")
    n, h = _array(theta_n_upper95, (4,)), _array(theta_h, (4,))
    _require(np.all((0 <= n) & (n <= _N_MAX)) and np.all((0 <= h) & (h < _H_MAX)),
             "Ru coverage premise unmet")
    means, variances, counts = [], [], []
    for series, ratios in zip(net_rates, bed_q_over_kp):
        rates = np.asarray(series, dtype=float)
        ratio = np.asarray(ratios, dtype=float)
        _require(rates.ndim == 1 and rates.size >= 3 and np.isfinite(rates).all() and np.all(rates > 0),
                 "need at least three positive rates at each pressure")
        _require(ratio.shape in ((), (1,), rates.shape) and np.all((0 <= ratio) & (ratio <= _RU_Q_MAX)),
                 "measured bed Q/Kp outside Ru design")
        y = [log(v) for v in rates / (1-ratio)]
        counts.append(len(y))
        means.append(fmean(y))
        variances.append(max(variance(y), log_sigma_floor**2)/len(y))
    x = [log(p / 10000) for p in _RU_H2]
    sxx = fsum(v*v for v in x)
    beta = fsum(a/sxx*b for a, b in zip(x, means))
    terms = [(a/sxx)**2*v for a, v in zip(x, variances)]
    se, df = sqrt(fsum(terms)), _ru_df(terms, counts)
    return dict(beta_H2=beta, sigma_beta=se, point_log_rate_se=list(map(sqrt, variances)),
                df=df, ci95=_ci(beta, se, student_t.ppf(.975, df)) if df else None)


def _ru(kp, replicates):
    _require(type(replicates) is int and replicates >= 3, "at least three Ru replicates per point")
    total, nitrogen = 280000, 250000
    kh, ahh = Q(1, 4), 4
    x = [log_positive(Q(p, 10000)) for p in _RU_H2]
    sxx = sum(u**2 for u in x)
    points, theta = [], []
    for p in _RU_H2:
        balance = total - nitrogen - p
        _require(balance >= 10000, "insufficient Ar plus inert tracer")
        eq = _BAR * sqrt_interval(kp * Q(nitrogen, _BAR) * Q(p, _BAR)**3)
        ppm = float(mid(eq)) * 1e6 / total
        result = solve_frumkin(sqrt_interval(kh * Q(p, _BAR)), ahh)
        _require(result.status == "certified" and result.theta.upper < _H_MAX,
                 "Ru hydrogen isotherm outside design")
        theta.append(result.theta)
        points.append(dict(p_H2_Pa=p, p_Ar_plus_tracer_Pa=balance, theta_H_design=float(mid(result.theta)),
                           p_NH3_eq_Pa=float(mid(eq)), ppm_eq=ppm,
                           outlet_NH3_ppm_max=float(eq.lower) * 1e6 / total * sqrt(_RU_Q_MAX)))

    def slope(m, barrier):
        # At fixed K_H and a_HH the same a_TS applies at every pressure.
        y = [m * log_positive(h) + (2 - m) * log_positive(1 - h) - barrier * h for h in theta]
        return sum(u * v for u, v in zip(x, y)) / sxx

    bias = Q("0.010")
    df = _ru_df([float(mid(u))**2 for u in x], [replicates]*4)
    critical_t = float(student_t.ppf(.975, df))
    cases = {}
    for key, low in (("repulsive", 0), ("attractive", -1)):
        bands = [slope(m, 4).hull(slope(m, low)) for m in (0, 1)]
        gap = bands[1].lower - bands[0].upper
        available = gap - 2 * (Q(str(_MODEL_ALLOWANCE)) + bias)
        _require(available > 0, "Ru model intervals overlap")
        limit = float(available * sqrt_interval(sxx).lower) / 2
        cases[key] = dict(a_TS=[low, 4], beta_by_m=[[float(b.lower), float(b.upper)] for b in bands],
                          gap=float(gap), gap_after_allowances=float(available),
                          normal_approx_relative_rate_se_max=limit/_Z,
                          relative_rate_se_max=round(limit/critical_t, 12))
    return dict(
        material="Ru", p_N2_Pa=nitrogen, p_total_Pa=total, points=points,
        model=dict(K_H_per_bar=float(kh), a_HH=ahh, m=["pure_dissociation", "H_assisted"],
                   rate_factor="theta_H^m*(1-theta_H)^(2-m)*exp(-a_TS*theta_H)",
                   assumptions=["weak_reactive_N", "cleavage_limited", "shared_isotherm",
                                "constant_a_TS_across_pressures", "verify_full_N_bias_per_class"]),
        estimator=dict(function="estimate_ru", method="OLS_mean_log_forward_rate_vs_log_H2",
                       min_independent_replicates_per_point=3, Sxx=float(mid(sxx)),
                       weights=[float(mid(u / sxx)) for u in x],
                       correction="(r_raw-r_empty)/(1-measured_bed_average_Q_over_Kp)",
                       Q_over_Kp_max=_RU_Q_MAX, variance="within_point_Welch_Satterthwaite",
                       reference_pair_Pa=[9000, 11000],
                       geometric_gain=sqrt(2 * float(mid(sxx))) / log(11 / 9)),
        error_budget=dict(normal_z95=_Z, normal_approximation="large_sample_reference_only",
                          planned_replicates_per_point=replicates, equal_point_se_df=df,
                          student_t_95=round(critical_t, 12), model_allowance_per_class=_MODEL_ALLOWANCE,
                          systematic_bias_per_class=float(bias), cases=cases,
                          criterion="2*actual_t_CI_half_width < gap_after_allowances",
                          planning="Stay below the equal-SE t limit. Recompute df and CI for actual replicates.",
                          bias_premise="Independently verify full-N slope bias across all four pressures.",
                          planning_noise="iid_log_rate_point_means_small_relative_error"),
        coverage=dict(reactive_N_one_sided_95_upper_ML_max=_N_MAX, H_ML_strict_max=_H_MAX,
                      N_method="15N2_SSITKA_in_situ_at_each_setpoint", H_method="H2_D2_transient_inventory"),
        controls=dict(differential_reactor_lining=["quartz", "gold"], lines="SilcoNert",
                      line_T_K_strict_min=423, getter_ppb_strict_max={"O2": 10, "H2O": 10},
                      required=["empty_bed_subtraction", "inert_SSITKA_tracer", "CRDS_or_GC-MS_linearity"]),
        kie_companion=dict(role="separate_experiment", T_K_example=list(range(473, 674, 50)),
                           min_temperatures=5, quadratic_parameters=3, three_T_residual_df=3 - 3,
                           reference_curvature_fraction=0.00401, reference_design="three_temperature_v3_reference",
                           required=["replicate_variance", "power_analysis", "verify_Wigner_convex_domain"]))


def estimate_mvk(point_indices, times, rates, cov_log_rates):
    """GLS for randomized matched points 0,1,2 with repeated center and linear log drift."""
    n = len(times)
    idx = _array(point_indices, (n,))
    t, r = _array(times, (n,)), _array(rates, (n,))
    _require(set(idx) == {0, 1, 2} and np.sum(idx == 1) >= 2 and np.all(r > 0) and np.ptp(t) > 0,
             "need matched rates and repeated center")
    design = np.column_stack((np.eye(3)[idx.astype(int)], (t - t.mean()) / np.ptp(t)))
    _require(np.linalg.matrix_rank(design) == 4, "drift is confounded with pressure")
    cov = _covariance(cov_log_rates, n)
    _require(np.linalg.eigvalsh(cov)[0] > 0, "GLS requires positive definite covariance")
    whiten = np.linalg.cholesky(cov)
    q, upper = np.linalg.qr(np.linalg.solve(whiten, design))
    coef = np.linalg.solve(upper, q.T @ np.linalg.solve(whiten, np.log(r)))
    inverse = np.linalg.solve(upper, np.eye(4))
    parameter_cov = inverse @ inverse.T
    w = np.array([-1., 0., 1., 0.]) / log(_MVK_H2[-1] / _MVK_H2[0])
    slope, se = w @ coef, sqrt(w @ parameter_cov @ w)
    point_se = np.sqrt(np.diag(parameter_cov)[:3])
    disjoint = 2 * (_Z * se + _MODEL_ALLOWANCE) < _MVK_GAP
    return dict(I_MvK=float(slope), sigma_I=se, ci95=_ci(slope, se),
                point_log_rate_se=point_se.tolist(), protocol_precision=bool(disjoint and np.all(point_se < _MVK_SE_MAX)),
                log_rate_drift_per_time=float(coef[-1] / np.ptp(t)),
                disjoint_precision=disjoint)


def isotope_balance(times, net_inflow, jacobian, *, plateau_start, steady_tolerance, max_condition):
    """Blank-corrected inlet minus outlet molar flows, columns 28,29,30,14NH3,15NH3."""
    t = _time(times)
    flows = _array(net_inflow, (len(t), 5))
    j = np.asarray(jacobian, dtype=float)
    _require(j.ndim == 2 and j.shape[0] in (5, 5 * len(t)) and j.shape[1] == 5
             and np.isfinite(j).all(), "need calibrated five-channel sensitivity matrix")
    plateau = t >= plateau_start
    _require(t[0] < plateau_start and plateau.sum() >= 2 and 0 <= steady_tolerance < np.inf
             and 1 <= max_condition < np.inf, "invalid steady window or calibration limits")
    # Remove column units before either SVD test. Scale by peak first to
    # avoid overflow/underflow in the norm, preserving any zero columns.
    peak = np.max(np.abs(j), axis=0)
    scaled = j / np.where(peak > 0, peak, 1.)
    norms = np.linalg.norm(scaled, axis=0)
    scaled /= np.where(norms > 0, norms, 1.)
    rank = int(np.linalg.matrix_rank(scaled))
    condition = float(np.linalg.cond(scaled)) if rank == 5 else None
    uptake = flows @ [0, 1, 2, 0, 1]
    steady = bool(np.max(np.abs(uptake[plateau])) <= steady_tolerance)
    identifiable = condition is not None and condition <= max_condition
    rate = float(-flows[plateau, 3:].sum(axis=1).mean())
    return dict(delta_L15=float(_integral(t, uptake)[-1]), dot_L15=uptake.tolist(),
                steady=steady, rank=rank, condition_number=condition, identifiable=identifiable,
                net_NH3_rate=rate if steady and identifiable else None)


def _mvk(kp):
    nitrogen, anchor = 100000, 600

    def point(h, a):
        scale = (h / _BAR)**1.5 / (a / _BAR)
        quotient = 1 / ((nitrogen / _BAR) * scale**2)
        upper = quotient / float(kp.lower)
        _require(upper < .05, "MvK design too close to equilibrium")
        return dict(p_H2_Pa=h, p_NH3_Pa=a, vacancy_odds_per_K_V=scale,
                    Q_over_Kp=quotient / float(mid(kp)), Q_over_Kp_upper=upper)

    matched = [point(h, anchor * (h / _MVK_H2[1])**1.5) for h in _MVK_H2]
    for key in ("vacancy_odds_per_K_V", "Q_over_Kp"):
        _require(all(isclose(p[key], matched[1][key], rel_tol=1e-14) for p in matched),
                 "unmatched MvK trajectory")
    grid = [point(h, a) for h in _MVK_H2 for a in (300, anchor, 1150 if h == _MVK_H2[0] else 1200)]
    span = _MVK_H2[-1] / _MVK_H2[0]
    return dict(
        material="Ni/LaN", p_N2_Pa=nitrogen, matched_trajectory=matched,
        p_NH3_Pa="600*(p_H2_Pa/306250)^(3/2)", grid=grid,
        max_Q_over_Kp=max(p["Q_over_Kp_upper"] for p in grid),
        grid_role=["bound_shared_b_psi_g_psi", "check_assumptions"],
        assumptions=["common_vacancy_order", "fast_equilibrium_odds=K_V*p_H2^(3/2)/p_NH3",
                     "forward_or_shared_1-Q/Kp", "one_refill_path_per_model",
                     "ideal_activities_distal_sqrt_H2", "shared_differentiable_inhibition_psi"],
        estimator=dict(function="estimate_mvk", contrast="drift_corrected_endpoint_log_rate_secant",
                       local="beta+1.5*gamma=m/2+b_psi+1.5*g_psi",
                       secant="m/2+delta_log_psi/delta_log_H2", K_V_sensitivity=0,
                       branch_gap=_MVK_GAP, matched_beta_gamma_gap=_MVK_GAP / 1.5,
                       H2_span=span, log_H2_span=log(span), order="randomized",
                       drift="repeated_center_linear_GLS_full_log_rate_covariance"),
        error_budget=dict(protocol_relative_rate_se_max=_MVK_SE_MAX, model_allowance_per_class=_MODEL_ALLOWANCE,
                          original_design_reference_se=.042, reference_qualifies_for_95pct_separation=False,
                          normal_z95=_Z, sigma_I_strict_max=_MVK_SIGMA_I,
                          independent_endpoint_se_strict_max=_MVK_SE_MAX,
                          criterion="2*(z*sigma_I+allowance)<branch_gap_after_shared_suppression_control"),
        reagents=dict(supplier="Sigma-Aldrich", depleted_14NH3=dict(catalog="608777", atom_percent_14N=99.99),
                      enriched_15N2=dict(catalog="917540", atom_percent_15N_min=99.8),
                      per_cylinder=["acid_trap_15N2", "quantify_15NH3_blank", "quantify_NOx_blank"],
                      batch_residual_15N_atom_percent_max=.0087, alternative="subtract_and_propagate_error"),
        ssitka=dict(function="isotope_balance", channels=[28, 29, 30, "14NH3", "15NH3"],
                    jacobian="Five columns, five rows per calibration or time point, unit L2 column norms.",
                    steps=["15N2_switch", "integrate_full_transient", "verify_steady_dot_L15_zero",
                           "full_column_rank_scaled_Jacobian", "calibrate_condition_number_limit",
                           "independent_total_rate_at_low_NH3_anchor"],
                    low_NH3_anchor_Pa=300, calibrated_isotopologue_selective_IR=["CRDS", "QCL"],
                    alternative_HR_MS=dict(resolution_min=2500,
                                           calibrate_crosstalk_m_z={"H2O": 18.0106, "14NH2D": 18.0328})),
        controls=dict(transfer="anhydrous_glovebox", inline_H2O_ppb_strict_max=50))


def finite_inventory(t, L, G, J, f0, fg0) -> tuple[float, float]:
    """Closed two-pool solution. L and J count N atoms, G counts N2 molecules."""
    t, L, G, J, f0, fg0 = map(float, (t, L, G, J, f0, fg0))
    _require(all(map(isfinite, (t, L, G, J, f0, fg0))) and t >= 0 and L > 0 and G > 0 and J >= 0
             and 0 <= f0 <= 1 and 0 <= fg0 <= 1, "invalid time, inventory, flux or isotope fraction")
    if not t or not J or f0 == fg0:
        return f0, fg0
    # The contrast relaxes exponentially while L*fs + 2G*fg is conserved.
    transfer = (fg0 - f0) * -expm1(-t * (J / L + J / G / 2))
    return f0 + transfer / (1 + L / G / 2), fg0 - transfer / (1 + 2 * (G / L))


def estimate_exchange(t, L, G, f0, fg0, fs, fg, covariance):
    """Invert a resolved paired endpoint. Covariance order is L,G,f0,fg0,fs,fg."""
    finite_inventory(t, L, G, 0, f0, fg0)
    _require(t > 0 and _F0[0] <= f0 <= _F0[1] and 0 <= fs <= 1 and 0 <= fg <= 1,
             "need batch natural abundance and a positive-time paired endpoint")
    c0, c = fg0 - f0, fg - fs
    _require(0 < c <= c0, "unresolved or increasing isotope contrast")
    cov = _covariance(covariance, 6)
    for contrast, i in ((c0, 2), (c, 4)):
        variance = cov[i, i] + cov[i+1, i+1] - 2 * cov[i, i+1]
        _require(contrast > _Z * sqrt(max(0., variance)), "isotope contrast unresolved at 95%")
    balance = L * (fs - f0) + 2 * G * (fg - fg0)
    v = np.array([fs - f0, 2 * (fg - fg0), -L, -2 * G, L, 2 * G])
    sigma_balance = sqrt(max(0., v @ cov @ v))
    conserved = isclose(L * fs + 2 * G * fg, L * f0 + 2 * G * fg0, rel_tol=1e-14)
    _require(conserved or abs(balance) <= _Z * sigma_balance, "closed inventory violated")
    gas_share = 2 * G / (L + 2 * G)
    capacity, decay = L * gas_share, log(c0 / c)
    J = capacity * decay / t
    gradient = np.array([gas_share**2 * decay, 2 * (1 - gas_share)**2 * decay,
                         -capacity / c0, capacity / c0, capacity / c, -capacity / c]) / t
    se = sqrt(max(0., gradient @ cov @ gradient))
    interval = _ci(J / 2, se / 2)
    interval[0] = max(0., interval[0])
    return dict(J_atoms_per_time=J, sigma_J=se, balance_residual=balance, sigma_balance=sigma_balance,
                r_ex_N2_ci95=interval)


def exchange_comparison(r_ex_ci, r_NH3_ci, *, residual_HD_upper, residual_HD_max,
                        matched_vacancies, positive_control, eta_esc=_ESCAPE):
    """Compare N2 exchange with synthesis using calibrated simultaneous rate bounds."""
    lo, hi = _array(r_ex_ci, (2,))
    a, b = _array(r_NH3_ci, (2,))
    e, f = _array(eta_esc, (2,))
    _require(0 <= lo <= hi and 0 < a <= b and _ESCAPE[0] <= e <= f <= _ESCAPE[1]
             and 0 <= residual_HD_upper < np.inf and 0 <= residual_HD_max < np.inf,
             "invalid rates, escape probability or residual inventory")
    controls_pass = all(isinstance(flag, (bool, np.bool_)) and flag
                        for flag in (positive_control, matched_vacancies))
    if not (controls_pass and residual_HD_upper <= residual_HD_max):
        return dict(premise="unmet", comparison=None)
    lower, upper = lo / f, hi / e
    status = "meets_bound" if lower >= b / 2 else "below_bound" if upper < a / 2 else "inconclusive"
    return dict(premise="conditional_on_residual_ceiling", comparison=status,
                corrected_r_ex=[float(lower), float(upper)])


def _exchange():
    return dict(
        material="LaN", T_K=673, p_H2_feed_Pa=0, p_D2_feed_Pa=0, pre_reduction_pair=["H2", "D2"],
        calibration=dict(first="positive_exchange_independent_aliquot", T_K=[723, 823],
                         required=["nonzero_sensitivity", "batch_natural_abundance",
                                   "exhaustive_15N_equilibration_for_L", "measure_fg0",
                                   "measure_G_hot_cold_pump_sampling_lines", "account_for_MS_bleed",
                                   "residual_H_plus_D_limit_at_preserved_vacancies"]),
        model=dict(function="finite_inventory", L="exchangeable_N_atoms", G="loop_N2_molecules",
                   J="exchanged_N_atoms_per_time", f0_range=list(_F0), G_example_umol=[50, 100],
                   equations=["L*dfs/dt=J*(fg-fs)", "2*G*dfg/dt=-J*(fg-fs)"],
                   conserved="L*fs+2*G*fg", decay_rate="J*(1/L+1/(2*G))",
                   equilibrium="(L*f0+2*G*fg0)/(L+2*G)",
                   required=["constant_L_G_J", "well_mixed", "no_unmodelled_bleed_or_net_uptake"]),
        estimator=dict(function="estimate_exchange", contrast="(fg-fs)/(fg0-f0)",
                       covariance_order=["L", "G", "f0", "fg0", "fs", "fg"],
                       method="resolved_endpoint_delta_method", normal_z95=_Z,
                       unresolved_or_failed_balance="inconclusive"),
        comparison=dict(function="exchange_comparison", r_ex_N2="J/2", eta_esc=list(_ESCAPE),
                        criterion="r_ex/eta_esc >= r_NH3/2", require_simultaneous_rate_bounds=True,
                        r_ex_over_r_NH3_threshold_range=[eta / 2 for eta in _ESCAPE],
                        match_vacancies=["H2_reduced", "D2_reduced", "exchange", "synthesis"],
                        vacancy_assays=["gravimetry", "XRD", "NH3_release"],
                        monitor_during_vacuum_anneal_and_exchange=["H", "D", "NHx", "OH-", "HD"],
                        residual_ceiling_failure="unmet", net_D_consumption_required=False),
        controls=dict(transfer="hermetic_inert_no_air", assays=["combustion_IRMS", "SIMS"],
                      optional="in_situ_H2_titration_with_total_N_balance",
                      pre_separation=dict(methods=["GC", "cryogenic"], remove=["CO", "NO"]),
                      alternative_HR_MS_resolution_strict_min=30000,
                      interference_resolution={"15N2_NO": 13458, "15N2_12C18O": 28351},
                      simultaneous_m_z=[28, 29, 30]))


def eta_critical(fe_lower, h=0.):
    """Loss-to-productive-charge ratio at equality, with unrecovered fraction h."""
    _require(0 < fe_lower <= 1 and 0 <= h < 1, "invalid FE or unrecovered fraction")
    return float((1 - Q(str(h))) / Q(str(fe_lower)) - 1)


_LEDGER = ("free_NH3_mol", "bound_Li3N_mol", "LiH_mol", "H2_mol", "Li_initial_C",
           "Li_final_C", "SEI_C", "double_layer_C", "Q_total_C")


def electron_ledger(measurements, covariance):
    """Independent end-state assays with covariance in the protocol's input order."""
    _require(set(measurements) == set(_LEDGER), "expected exactly the mutually exclusive assays")
    x = _array([measurements[k] for k in _LEDGER], (len(_LEDGER),))
    _require(np.all(x[:-2] >= 0) and x[-1] > 0 and x[0] + x[1] > 0, "invalid charge or amount")
    cov = _covariance(covariance, len(x))
    # Differentiate in the original measurement units, retaining all cross terms.
    free, bound, lih, gas, initial, final, sei, dl, total = np.diag(
        [3 * _F, 3 * _F, 2 * _F, 2 * _F, 1., 1., 1., 1., 1.])
    productive = free + bound
    other = lih + gas + final - initial + sei + dl

    def report(value, grad):
        se = sqrt(max(0., grad @ cov @ grad))
        return dict(value=float(value), se=se, ci95=_ci(value, se))

    def ratio(num, den):
        value = (num @ x) / (den @ x)
        return report(value, (num - value * den) / (den @ x))

    residual = productive + other - total
    margin = total - productive - sei
    return dict(balance_residual_C=report(residual @ x, residual),
                charge_inequality_margin_C=report(margin @ x, margin), FE=ratio(productive, total),
                eta=ratio(sei, productive), other_to_productive=ratio(other, productive),
                delta_Li_C=float((final - initial) @ x))


def _shift_mV(a_li, temperature):
    _require(0 < a_li <= .10 and 0 < temperature < np.inf, "outside planar alloy activity window")
    return -1000 * _R * temperature * log(a_li) / _F


def planar_duration(times_s, current_A, nh3_flux_mol_s, blank_mol, blank_sd_mol, sigma_eta,
                    *, sigma_eta_target, a_li, local_mV, Ru_ohm, T_K=298.15):
    """Select the first qualified pilot endpoint. Cathodic current is negative."""
    t = _time(times_s)
    _require(t[0] == 0 and 0 < sigma_eta_target < np.inf, "invalid pilot start or precision target")
    current, flux, blank, sd, se, voltage, resistance = (
        _array(np.broadcast_to(x, t.shape), t.shape)
        for x in (current_A, nh3_flux_mol_s, blank_mol, blank_sd_mol, sigma_eta, local_mV, Ru_ohm))
    _require(np.all((resistance >= 0) & (sd > 0) & (se >= 0) & (blank >= 0)), "invalid pilot inputs")
    corrected = voltage - 1000 * current * resistance
    in_window = np.logical_and.accumulate((corrected > 0) & (corrected < _shift_mV(a_li, T_K)))
    charge = -_integral(t, current)
    signal = _integral(t, flux) - blank[1:]
    passed = in_window[1:] & (charge > 0) & (signal > 20 * sd[1:]) & (se[1:] <= sigma_eta_target)
    hits = np.flatnonzero(passed)
    if not len(hits):
        return None
    i = hits[0]
    return dict(duration_s=float(t[i + 1]), Q_total_C=float(charge[i]), net_15NH3_mol=float(signal[i]))


def _li():
    floor, example = .98 - 2 * .02, .96 - 2 * .06
    critical = eta_critical(floor)
    alternatives = [.06, .08]
    power = .8
    margin = min(critical - alternatives[0], alternatives[1] - critical)
    _require(margin > 0, "loss scenarios must straddle the high-FE threshold")
    se = margin / (_Z + NormalDist().inv_cdf(power))
    shift, potential, frequency = _shift_mV(.10, 298.15), 25, 10000
    _require(0 < potential < shift, "setpoint outside underpotential window")
    return dict(
        high_fe_sei=dict(stratum="Du_2022", FE_target=[floor, 1.], eta_crit=critical,
                         eta_alternatives=alternatives, FE_ceilings=[1 / (1 + x) for x in alternatives],
                         normal_z95=_Z, power=power, sigma_eta_max=se, sigma_eta_pp_max=100 * se),
        planar_alloy=dict(stratum="Ga_Li_planar", required="measured_planar_FE_lower",
                          eta_crit_function="eta_critical", example_FE_lower=example,
                          example_eta_crit=eta_critical(example), inherit_high_FE_target=False),
        criterion=dict(FE_ceiling="(1-h)/(1+eta)", h="unrecovered_fraction_only",
                       closed_interval_exclusion="eta_lower>eta_critical(FE_lower,h)",
                       required=["verify_charge_inequality_Q_total_ge_(1+eta)*Q_N",
                                 "independent_charge_closure_CI_and_eta_CI", "no_cross_stratum_pooling"]),
        ledger=dict(function="electron_ledger", input_and_covariance_order=list(_LEDGER),
                    method="full_covariance_delta_method", normal_z95=_Z, F_C_mol=_F,
                    sampling=["parallel_equivalent_cells", "calibrated_nondestructive_stages"],
                    Q_N="3F*(free_NH3_mol+bound_Li3N_mol)", eta="SEI_C/Q_N",
                    other_to_productive="(2F*(LiH_mol+H2_mol)+Li_final_C-Li_initial_C+SEI_C+double_layer_C)/Q_N",
                    assays=dict(free_NH3="dissolved_plus_gas_trapped_15NH3",
                                bound_Li3N="Li3_15N_D2O_hydrolysis_15NH3_once_no_acid_digest_sum",
                                LiH="D2O_HD_release", H2="headspace_plus_dissolved_before_hydrolysis",
                                Li="initial_and_final_metal_plus_alloy_stripping_dedicated_parallel_electrode",
                                SEI="electrolyte_degradation_quantitative_NMR", double_layer="non_Faradaic"),
                    excluded=["total_element_ICP_OES_for_Li", "duplicate_hydrolysis_products"]),
        pilot=dict(function="planar_duration", mode="potentiostatic", setpoint_mV_vs_Li=potential,
                   T_K=298.15, a_Li_max=.10, min_shift_mV=shift, shift_mV="-1000*R*T*ln(a_Li)/F",
                   geometry=["mirror_polished_planar", "guard_ring_or_recessed_disk"],
                   required=["no_preexisting_bulk_Li0", "measure_I(t)", "measure_15NH3_flux",
                             "operando_EIS_Ru(t)", "local_micro_reference", "positive_N2_and_proton_supply",
                             "calibrate_stratum_specific_sigma_eta_target"],
                   window="0<U_local-I*Ru<delta_E", logger_Hz=frequency, blind_spot_us=1e6 / frequency,
                   net_15NH3_blank_sigma_strict_min=20, duration_s=None,
                   insufficient_pilot="withhold_duration_until_recalibration"),
        operando_7Li_NMR=dict(calibrate=["known_microgram_metallic_Li_standards", "mass_LOD", "delta_t"],
                              literature_LOD_ug_approx=3.89,
                              null_scope="no_steady_Li0_inventory_above_calibrated_LOD_at_delta_t",
                              cumulative_flux_bound_from_null=None,
                              cumulative_flux_requires="independent_minimum_lifetime_or_rate_upper_bound"))


def build_protocols(*, ru_replicates=3) -> dict:
    """Return fresh design records. No measurements or laboratory outcomes are imputed."""
    kp = shomate_kp(_T)
    _require(kp.lower > 0, "invalid Shomate Kp")
    protocols = dict(oed1=_ru(kp, ru_replicates), oed2=_mvk(kp), oed3=_exchange(), li_sei_alloy=_li())
    for key, row in protocols.items():
        row.update(schema="formalchemgen.oed_protocol@3", protocol_id=key, stage="design",
                   inference="conditional_model_class_exclusion_only",
                   unmet_assumptions="withhold_exclusion")
        if key in ("oed1", "oed2"):
            row.update(T_K=float(_T), Kp_bar_inverse_squared=float(mid(kp)),
                       Kp_interval=[float(kp.lower), float(kp.upper)],
                       thermodynamics="NIST_Shomate_1_bar_ideal_partial_pressures")
    return protocols
