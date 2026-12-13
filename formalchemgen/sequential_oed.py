"""Seeded NH3 design simulations. All observations and precision targets are synthetic.

The caller owns serialization under examples/nh3_deep/in_silico_oed/. These
records are never inputs to the literature falsification scorecard.
"""

import math
from fractions import Fraction
from random import Random
from statistics import NormalDist, fmean, variance

import numpy as np

from . import nh3_thermal_models as thermal
from .oed_v3 import estimate_mvk, finite_inventory


def _run(seed, max_steps, target, acquire, *, point_limit=None, readings_per_observation=1, **record):
    """Count acquisition batches, including the pilot, against a finite budget."""
    rng = Random(seed)
    trajectory = []
    best = math.inf
    stalled = 0
    readings = 0
    reason = "budget_exhausted"
    for step in range(max_steps):
        mode = "pilot" if step == 0 else "balanced_fallback" if stalled >= 2 else "adaptive"
        row = acquire(mode, rng)
        readings += readings_per_observation * len(row["observations"])
        se = row["uncertainty"]
        initial = trajectory[0]["uncertainty"] if trajectory else se
        # A precise slope alone cannot compensate for a poorly measured point.
        ratio = se / target
        if point_limit is not None:
            ratio = max(ratio, max(row["point_se"]) / point_limit)
        row.update(step=step + 1, cumulative_readings=readings, selection=mode, contraction=1 - se / initial,
                   max_precision_ratio=ratio)
        trajectory.append(row)
        if ratio <= 1:
            reason = "precision_reached"
            break
        if ratio < best:
            best, stalled = ratio, 0
        elif mode == "balanced_fallback":
            reason = "no_contraction"
            break
        else:
            stalled += 1
    return dict(
        schema="sequential_oed@1", provenance="in_silico_simulation", seed=seed,
        stopping_rule=dict(target_uncertainty=target, max_point_se=point_limit,
                           max_steps=max_steps, criterion="Meet all applicable precision limits."),
        no_contraction_fallback="If max_precision_ratio fails to reach a new minimum for two batches, "
                                "resample the full design once. Stop inconclusive if still stalled.",
        trajectory=trajectory, reading_count=readings, converged=reason == "precision_reached", stop_reason=reason,
        estimate=row["estimate"], initial_uncertainty=initial, final_uncertainty=se,
        contraction=row["contraction"], **record,
    )


def _contrast(seed, max_steps, points, weights, observe, sigma, target, *, point_limit=None,
              power_effect=None, refit=None, **metadata):
    """Select by point-mean variance reduction, optionally refit the full raw design."""
    # A reference used only for bracketing has zero contrast weight.
    active = [i for i, w in enumerate(weights) if w != 0]
    samples = {i: [] for i in active}
    gains = {}
    point_se = {}

    def acquire(mode, rng):
        if mode == "adaptive":
            over = [i for i in active if point_limit is not None and point_se[i] > point_limit]
            indices = [max(over, key=point_se.get) if over else max(active, key=gains.get)]
        else:
            indices = active * (3 if mode == "pilot" else 1)
            rng.shuffle(indices)
        observations = []
        for i in indices:
            reading = observe(points[i], rng)
            samples[i].append(reading["log_response"])
            observations.append(dict(point_index=i, **reading))

        # Independent Gaussian replicates. A low pilot variance must not erase
        # the assumed noise floor. These are descriptive SEs at each look.
        empirical = []
        for i, values in samples.items():
            n = len(values)
            s2 = variance(values)
            empirical.append(s2)
            v = max(sigma**2, s2)
            point_se[i] = math.sqrt(v / n)
            gains[i] = weights[i]**2 * v / (n * (n + 1))
        row = dict(observations=observations, replicate_counts=list(map(len, samples.values())),
                   sample_variance=empirical, next_variance_reduction=list(gains.values()))
        if refit is None:
            se = math.sqrt(math.fsum((weights[i] * point_se[i])**2 for i in active))
            row.update(estimate=math.fsum(weights[i] * fmean(samples[i]) for i in active),
                       uncertainty=se, point_se=list(point_se.values()))
        else:
            row.update(refit(observations))
            point_se.update({i: row["point_se"][i] for i in active})
        if power_effect is not None:
            z = NormalDist().inv_cdf(0.975)
            delta = power_effect / row["uncertainty"]
            row["nominal_fixed_design_power"] = NormalDist().cdf(delta - z) + NormalDist().cdf(-delta - z)
        return row

    return _run(
        seed, max_steps, target, acquire, point_limit=point_limit, design_points=points,
        active_point_indices=active, contrast_weights=weights, assumed_log_response_sigma=sigma,
        selection_rule="Three shuffled replicates per active point, then prioritize any point "
                       "above its SE limit, otherwise maximize the predicted contrast variance reduction.",
        uncertainty_metric=("Independent point-mean SEs propagated through the contrast, using "
                            "the larger of replicate and assumed variances. No sequential coverage claim."
                            if refit is None else "GLS endpoint contrast SE with known log-rate noise and fitted drift."),
        **metadata,
    )


def _midpoint(interval):
    return float((interval.lower + interval.upper) / 2)


def _oed1(seed, max_steps):
    points = []
    for p in (5000, 8000, 12500, 20000):
        graph = thermal.NH3_HAssisted_NNH(
            weak_nitrogen=True, K_H=Fraction(1, 4), a_HH=4, a_TS=2,
            p_N2=250000, p_H2=p, p_NH3=3, T_temp=Fraction("673.15"),
        )
        obs = thermal.evaluate_thermal(graph).observables
        points.append(dict(p_H2_Pa=p, p_NH3_Pa=3, theta_H=_midpoint(obs["theta_H"]),
                           Q_over_Kp=_midpoint(obs["beta_eq"]), net_tof_s_inv=_midpoint(obs["tof_nh3"])))
    x = [math.log(p["p_H2_Pa"] / 10000) for p in points]
    sxx = math.fsum(v**2 for v in x)
    sigma = 0.035

    def observe(point, rng):
        raw = point["net_tof_s_inv"] * math.exp(rng.gauss(0, sigma))
        corrected = raw / (1 - point["Q_over_Kp"])
        return dict(raw_rate=raw, corrected_rate=corrected, log_response=math.log(corrected))

    truth = math.fsum(v * math.log(p["net_tof_s_inv"] / (1 - p["Q_over_Kp"])) for v, p in zip(x, points)) / sxx
    return _contrast(
        seed, max_steps, points, [v / sxx for v in x], observe, sigma, 0.014, point_limit=0.017,
        observable="beta_H2", estimator="Four-point OLS of mean corrected log TOF vs log H2 pressure",
        Sxx=sxx, noise_model=dict(distribution="Gaussian", independent=True, scale="ln(net TOF)", sigma=sigma),
        synthetic_assumptions=dict(
            T_K=673.15, p_N2_Pa=250000, p_total_Pa=280000, K_H=0.25, a_HH=4, a_TS=2,
            precision_basis="Synthetic slope SE target 0.014. Point SE 0.017 is below the attractive triplicate t limit.",
            model="Weak-N H-assisted Ru, theta_N=0. Ideal gas, 3 Pa effective bed NH3. "
                  "Treat the simulated bed Q/Kp as measured exactly at each pressure.",
            rate_unit="s^-1", systematic_slope_allowance=0.010, beta_H2=truth,
        ),
    )


def _oed2(seed, max_steps):
    kp = _midpoint(thermal.equilibrium_kp(Fraction("673.15")))
    points = []
    x = []
    for p in (250000, 306250, 400000):
        ammonia = 600 * (p / 306250)**1.5
        q = (ammonia / 1e5)**2 / ((p / 1e5)**3 * kp)  # 1 bar N2
        x.append(math.log(p / 306250))
        points.append(dict(p_H2_Pa=p, p_NH3_Pa=ammonia, Q_over_Kp=q))
    m, b_psi, g_psi = 1, -0.02, -0.01
    invariant = m / 2 + b_psi + 1.5 * g_psi
    sigma, drift = 0.05, 0.002
    tick = 0

    def rate(point, rng):
        nonlocal tick
        tick += 1
        forward = (point["p_H2_Pa"] / 306250)**invariant
        return forward * (1 - point["Q_over_Kp"]) * math.exp(drift * tick + rng.gauss(0, sigma))

    def observe(point, rng):
        before, raw, after = rate(points[1], rng), rate(point, rng), rate(points[1], rng)
        # Linear drift fit between fresh, independent center readings. The
        # bracketed log contrast has variance (1 + 1/4 + 1/4) sigma^2.
        y = math.log(raw) - (math.log(before) + math.log(after)) / 2
        return dict(center_before=before, raw_rate=raw, center_after=after, log_response=y)

    indices, rates = [], []

    def refit(batch):
        for reading in batch:
            indices.extend((1, reading["point_index"], 1))
            rates.extend((reading["center_before"], reading["raw_rate"], reading["center_after"]))
        fit = estimate_mvk(indices, range(1, len(rates)+1), rates, np.eye(len(rates))*sigma**2)
        # Keep the exported trajectory independent of BLAS rounding differences.
        return dict(estimate=round(fit["I_MvK"], 12), uncertainty=round(fit["sigma_I"], 12),
                    point_se=[round(s, 12) for s in fit["point_log_rate_se"]],
                    log_rate_drift_per_time=round(fit["log_rate_drift_per_time"], 12),
                    disjoint_precision=fit["disjoint_precision"])

    sxx = math.fsum(v**2 for v in x)
    return _contrast(
        seed, max_steps, points, [v / sxx for v in x], observe,
        sigma * math.sqrt(1.5), 0.065, point_limit=0.033, readings_per_observation=3, refit=refit,
        observable="I_MvK", estimator="estimate_mvk GLS on all readings with repeated center and linear drift",
        noise_model=dict(distribution="Gaussian", independent=True, scale="ln(net rate)", sigma=sigma),
        synthetic_assumptions=dict(
            T_K=673.15, p_N2_Pa=100000, Kp_bar_inv2=kp, center_index=1, center_forward_rate=1,
            precision_basis="Synthetic SE targets 0.065 for I and 0.033 per point, below both 95% design limits.",
            selection_basis="Center-bracketed contrasts guide allocation only. Fit all three readings by GLS.",
            model="Ideal matched trajectory with constant vacancy odds and power-law suppression. "
                  "Assume SSITKA rates resolved and suppression known independently.",
            m=m, b_psi=b_psi, g_psi=g_psi, I_MvK=invariant, model_allowance=0.05,
            log_drift_per_reading=drift,
        ),
    )


def _oed3(seed, max_steps):
    L, G, f0, fg0 = 40.0, 75.0, 0.00366, 0.998
    truth = {"H2": 0.24, "D2": 0.14}
    sigma = 0.004
    grid = np.linspace(0, 0.6, 2401)
    log_weights = {arm: np.zeros_like(grid) for arm in truth}
    estimates, deviations = {}, {}
    pilot_time = 20.0
    fallback_times = [pilot_time, 150.0, 400.0]

    def acquire(mode, rng):
        if mode == "adaptive":
            # For either fraction |df/dJ| is proportional to t exp(-J*t*(1/L+1/(2G))).
            # Maximize local information for the less precise arm, keeping pairs intact.
            arm = max(deviations, key=deviations.get)
            t_opt = 1 / ((1 / L + 1 / (2 * G)) * estimates[arm])
            times = [min(max(t_opt, fallback_times[0]), fallback_times[-1])]
        else:
            times = [pilot_time] if mode == "pilot" else fallback_times
        observations = []
        for t in times:
            predictions = np.array([finite_inventory(t, L, G, float(j), f0, fg0) for j in grid])
            pair = {}
            for arm, J in truth.items():
                fs, fg = finite_inventory(t, L, G, J, f0, fg0)
                y = [rng.gauss(fs, sigma), rng.gauss(fg, sigma)]
                pair[arm] = dict(fs=y[0], fg=y[1], noiseless_fs=fs, noiseless_fg=fg)
                log_weights[arm] -= np.sum((predictions - y)**2, axis=1) / (2 * sigma**2)
            observations.append(dict(time_s=t, **pair))
        for arm, log_w in log_weights.items():
            weights = np.exp(log_w - log_w.max())
            weights /= weights.sum()
            estimates[arm] = float(weights @ grid)
            deviations[arm] = math.sqrt(weights @ (grid - estimates[arm])**2)
        return dict(observations=observations, estimate=estimates.copy(), posterior_sd=deviations.copy(),
                    uncertainty=max(deviations.values()))

    return _run(
        seed, max_steps, 0.0017, acquire, readings_per_observation=4, observable="J_umol_N_per_s",
        estimator="Independent grid posterior means from the paired solid and gas Gaussian likelihoods",
        uncertainty_metric="Larger posterior SD of the two conditional exchange fluxes (umol N/s)",
        selection_rule="Maximize local Fisher information at the less precise arm's posterior mean.",
        design_points=dict(pilot_time_s=pilot_time, fallback_times_s=fallback_times,
                           time_bounds_s=[fallback_times[0], fallback_times[-1]]),
        noise_model=dict(distribution="Gaussian", independent=True, scale="fs and fg fractions", sigma=sigma),
        synthetic_assumptions=dict(
            T_K=673.15, L_umol_N=L, G_umol_N2=G, f0=f0, fg0=fg0, J_umol_N_per_s=truth,
            precision_basis="Synthetic posterior SD target 0.0017 umol N/s conditional on exact L and G.",
            independent_uniform_J_grid=dict(lower=float(grid[0]), upper=float(grid[-1]), points=len(grid)),
            model="Fresh paired aliquots, matched vacancies, known constant inventories, no bleed. "
                  "Assume positive calibration and residual H+D control. Estimate exchange only, "
                  "conditional on that residual inventory.",
        ),
    )


def _kie(seed, max_steps):
    temperatures = [473, 523, 573, 623, 673]
    beta = [Fraction(1, t) for t in temperatures]
    midpoint = (max(beta) + min(beta)) / 2
    scale = (max(beta) - min(beta)) / 2
    # Residualize x² against 1 and x in exact arithmetic. This gives
    # reproducible quadratic contrast weights across BLAS implementations.
    x = [(b-midpoint)/scale for b in beta]
    x_mean = sum(x)/len(x)
    square_mean = sum(u**2 for u in x)/len(x)
    slope = sum((u-x_mean)*u**2 for u in x)/sum((u-x_mean)**2 for u in x)
    residual = [u**2-square_mean-slope*(u-x_mean) for u in x]
    norm_sq = sum(r*r for r in residual)
    weights = [float(r/norm_sq) for r in residual]
    B, c_H, c_D = -350.0, 60000.0, 30000.0
    points = [dict(T_K=t, mean_log_kie=B / t + math.log((1 + c_H / t**2) / (1 + c_D / t**2)))
              for t in temperatures]
    sigma = 0.0008
    effect = 0.001
    target = effect / (NormalDist().inv_cdf(0.975) + NormalDist().inv_cdf(0.8))

    def observe(point, rng):
        y = rng.gauss(point["mean_log_kie"], sigma)
        return dict(kie=math.exp(y), log_response=y)

    return _contrast(
        seed, max_steps, points, weights, observe, sigma, target, power_effect=effect,
        observable="quadratic_coefficient_log_KIE", estimator="OLS of mean log KIE on 1, x, x^2",
        noise_model=dict(distribution="Gaussian", independent=True, scale="ln(KIE)", sigma=sigma),
        synthetic_assumptions=dict(
            model="ln(KIE) = B/T + ln((1+c_H/T^2)/(1+c_D/T^2)), x = (1/T - midpoint)/scale",
            B_K=B, c_H_K2=c_H, c_D_K2=c_D, midpoint_inv_K=float(midpoint), scale_inv_K=float(scale),
            quadratic_coefficient_log_KIE=math.fsum(w * p["mean_log_kie"] for w, p in zip(weights, points)),
            power_planning=dict(effect=effect, two_sided_alpha=0.05, target_power=0.8,
                                scope="Fixed-design Gaussian planning approximation at each look"),
        ),
    )


def simulate_all(*, seed: int = 20261213, max_steps: int = 48) -> dict:
    """Return four JSON-ready trajectories with separate random streams and no file I/O."""
    if max_steps < 1:
        raise ValueError("max_steps must include at least the pilot batch")
    return dict(oed1=_oed1(seed, max_steps), oed2=_oed2(seed + 1, max_steps),
                oed3=_oed3(seed + 2, max_steps), multiT_kie=_kie(seed + 3, max_steps))
