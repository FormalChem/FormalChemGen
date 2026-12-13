"""Rational enclosures for the NH3 deep-theory models.

Inputs are integers, Fractions or closed rational intervals in consistent
units (beta times an energy must be dimensionless). Defaults illustrate the
equations and have no calibration. The evaluators return only I values.
An indicator is [1,1] for true, [0,0] for false and [0,1] when unresolved.
Invalid boxes raise ValueError. All evaluators accept budget= and share the
outer interval budget. Exhaustion raises ArithmeticError without predictions.
"""

from fractions import Fraction as Q
from functools import wraps

from .krawczyk_interval import (
    Enclosure, I, O, bounded, exp_interval_pos, hull, iv, log_positive,
    rounded, sqrt_interval,
)
from .schema import LinearBound

__all__ = (
    "evaluate_nitrogenase_lt", "evaluate_dynamic_sei_and_non_che",
    "evaluate_subsurface_and_ensemble", "evaluate_multimode_kie",
    "bounded_field_optimum", "hydride_imide_amide_cycles",
    "single_temperature_kie_fit", "invert_two_temperature_kie",
    "three_temperature_secants", "wigner_secant_shift",
)

_POS = LinearBound(0, strict_lower=True)
_NONNEG = LinearBound(0)
_UNIT = LinearBound(0, 1)
_INTERIOR = LinearBound(0, 1, True, True)


def _model(evaluate):
    @wraps(evaluate)
    def wrapped(*, budget=None, **parameters):
        result = bounded(lambda: evaluate(**parameters), budget)
        if isinstance(result, Enclosure):
            raise ArithmeticError(result.reason)
        return result
    return wrapped


def _param(value, name, domain=None):
    if isinstance(value, bool):
        raise TypeError(f"{name} requires an exact number")
    x = iv(value)
    if domain and not (domain.contains(x.lower) and domain.contains(x.upper)):
        raise ValueError(f"{name} outside {domain}")
    return x


def _positive(x):
    """Indicator for the strict inequality x > 0."""
    return I(int(x.lower > 0), int(x.upper > 0))


def _share(a, b):
    """Tight a/(a+b) for nonnegative independent boxes with positive sum."""
    def endpoint(x, y):
        return iv(x)/(iv(x)+y)
    return endpoint(a.lower, b.upper).hull(endpoint(a.upper, b.lower))


@_model
def evaluate_nitrogenase_lt(
    *, f=0, atp_per_electron=2, uncoupled=False, a_extra=0,
    delta_g_re=-2, delta_g_bind=1, p_N2=1, p_H2=1, k_f=1, k_r=1,
    k_cat=1, r_D2=1, r_other=0, W=1, abs_delta_g_atp=1, F=96485,
    delta_g_bare=1, work_unit="J/mol",
) -> dict[str, I]:
    """Lowe–Thorneley balance per N2 and a separate D2 turnover experiment.

    The six-electron comparator has no obligatory H2 or re/oa exchange.
    Extra H2 and ATP consumption remain independent inputs in that comparator.
    The LT-specific kinetic, isotope and ratchet laws apply only to LT.
    W, abs_delta_g_atp and delta_g_bare share work_unit (J/mol or kJ/mol).
    F is in C/mol. Both redox shifts are in V. The re/oa sum retains the
    common input unit of delta_g_re and delta_g_bind.
    """
    if type(uncoupled) is not bool:
        raise TypeError("uncoupled must be boolean")
    extra = _param(a_extra, "a_extra", _NONNEG)
    n = _param(atp_per_electron, "atp_per_electron", _NONNEG if uncoupled else LinearBound(2))
    h2 = _param(f, "f", _NONNEG) + int(not uncoupled)
    electrons = 6 + 2*h2
    efficiency = 6/electrons
    obs = dict(electrons_per_n2=electrons, h2_per_n2=h2, fe_bio=efficiency,
               h2_electron_flux_fraction=1-efficiency, atp_per_electron=n,
               atp_per_n2=n*electrons+extra, hd_per_d2_stoichiometry=O if uncoupled else iv(2))
    if uncoupled:
        return obs

    forward = _param(k_f, "k_f", _POS)*_param(p_N2, "p_N2", _POS)
    reverse = _param(k_r, "k_r", _POS)*_param(p_H2, "p_H2", _POS)
    occupancy = _share(forward, reverse)
    hd = 2*_param(r_D2, "r_D2", _NONNEG)
    other = _param(r_other, "r_other", _NONNEG)
    if (hd+other).lower <= 0:
        raise ValueError("D2 turnover requires positive total electron flux")
    work = _param(W, "W", _POS)
    limit = 2*_param(abs_delta_g_atp, "abs_delta_g_atp", _POS)
    if work.upper > limit.lower:
        raise ValueError("W exceeds the two-ATP work budget")
    faraday = _param(F, "F", _POS)
    if work_unit not in ("J/mol", "kJ/mol"):
        raise ValueError("work_unit must be J/mol or kJ/mol")
    joules = 1000 if work_unit == "kJ/mol" else 1
    bare = _param(delta_g_bare, "delta_g_bare", _POS)
    binding = iv(delta_g_bind)
    net = iv(delta_g_re)+binding
    obs.update(re_oa_delta_g=net, re_oa_rescue=_positive(binding)*(1-_positive(net)),
               theta_N2=occupancy, turnover_rate=_param(k_cat, "k_cat", _POS)*occupancy,
               hd_rate=hd, electron_rate=hd+other, hd_per_electron=_share(hd, other),
               redox_shift=joules*work/faraday, redox_shift_bound=joules*limit/faraday,
               driven_delta_g=bare-work, ratchet_exergonic=_positive(work-bare))
    return obs


@_model
def bounded_field_optimum(*, delta_mu_net, delta_alpha_net, E_max) -> dict[str, I]:
    """Optimize the field contribution at zero pH shift, including ties.

    The best reduction is max over 0 <= u <= E_max of |mu| u + alpha u²/2.
    It increases weakly with all three inputs. For alpha < 0 the maximizing
    magnitude is clipped at the stationary point. Otherwise use the boundary.
    The field interval encloses *all* optimizers, including both signs at ties.
    """
    mu, alpha = iv(delta_mu_net), iv(delta_alpha_net)
    radius = _param(E_max, "E_max", _POS)
    magnitude = I(0 if mu.contains(0) else min(abs(mu.lower), abs(mu.upper)),
                  max(abs(mu.lower), abs(mu.upper)))

    def optimum(m, a, r):
        u = min(r, (iv(m)/-a).lower) if a < 0 else r
        return u, iv(m)*u + iv(a)*iv(u)**2/2

    small, lo = optimum(magnitude.lower, alpha.lower, radius.lower)
    large, hi = optimum(magnitude.upper, alpha.upper, radius.upper)
    reduction = lo.hull(hi)
    if mu.lower > 0:
        field = I(small, large)
    elif mu.upper < 0:
        field = I(-large, -small)
    elif alpha.upper >= 0:
        field = I(-radius.upper, radius.upper)
    else:
        left, _ = optimum(-mu.lower, alpha.upper, radius.upper)
        right, _ = optimum(mu.upper, alpha.upper, radius.upper)
        field = I(-left, right)
    return dict(optimal_field=field, max_field_reduction=reduction,
                field_breakthrough=_positive(reduction))


@_model
def hydride_imide_amide_cycles() -> dict[str, I]:
    """Signed integer balances, products positive, in Li/N/H atom order."""
    atoms = {"LiH": (1, 0, 1), "Li2NH": (2, 1, 1), "LiNH2": (1, 1, 2),
             "N2": (0, 2, 0), "H2": (0, 0, 2), "NH3": (0, 1, 3)}
    capture = {"LiH": -4, "N2": -1, "Li2NH": 2, "H2": 1}
    release = {"Li2NH": -2, "H2": -4, "LiH": 4, "NH3": 2}
    convert = {"Li2NH": -1, "H2": -1, "LiH": 1, "LiNH2": 1}
    regenerate = {"LiNH2": -1, "H2": -1, "LiH": 1, "NH3": 1}
    cycles = {"imide": ((1, capture), (1, release)),
              "imide_amide": ((1, capture), (2, convert), (2, regenerate))}
    obs = {}
    for name, stages in cycles.items():
        net = dict.fromkeys(atoms, 0)
        for multiple, stage in stages:
            if any(sum(n*atoms[s][i] for s, n in stage.items()) for i in range(3)):
                raise ValueError(f"unbalanced {name} stage")
            for species, n in stage.items():
                net[species] += multiple*n
        if {s: n for s, n in net.items() if n} != {"N2": -1, "H2": -3, "NH3": 2}:
            raise ValueError(f"unclosed {name} cycle")
        obs.update({f"{name}_net_{s}": iv(n) for s, n in net.items()})
    return obs


@_model
def evaluate_dynamic_sei_and_non_che(
    *, L0=1, D=1, t=1, eta=0, h=0, kappa=1, c0=1, alpha=1, K_H=1, K_N=1,
    Q_N=None, Q_tot=None, Q_rec=None,
    a1=1, a2=1, b1=0, b2=0, mu1=0, mu2=0, alpha1=0, alpha2=0, c1=0, c2=0,
    E=0, delta_pH=0, U_eq0=0, mu_eq=0, alpha_eq=0, c_eq=0, E_max=1,
    delta_g1=-1, delta_g2=-1, delta_g_convert=-1, delta_g_regenerate=-1,
    theta=0, delta_phi_max=1, lambda_=1, gamma=1, Ea0=1,
) -> dict[str, I]:
    """Parabolic SEI, two affine barriers, chemical looping and promotion.

    j_nh3 is normalized by its constant positive prefactor. h counts lost
    product only. Supply all three charges to evaluate recovered FE as well
    as its upper bound. The field optimization is at zero pH shift. The
    first stage is common. The imide release uses delta_g2, the amide route
    uses two conversion and two regeneration steps. Stage energies may
    refer to different temperatures and pressures. Their
    sum differs from a single-condition reaction energy by interstage work.
    """
    initial = _param(L0, "L0", _POS)
    growth = 2*_param(D, "D", _POS)*_param(t, "t", _NONNEG)
    thickness = initial if growth == O else sqrt_interval(initial**2+growth)
    supply = _param(c0, "c0", _POS)/(1+_param(kappa, "kappa", _POS)*thickness)
    loss = _param(eta, "eta", _NONNEG)
    recovered = 1-_param(h, "h", LinearBound(0, 1, strict_upper=True))
    competition = _param(alpha, "alpha", _POS)*supply
    kh, kn = _param(K_H, "K_H", _NONNEG), _param(K_N, "K_N", _NONNEG)
    obs = dict(sei_thickness=thickness, proton_supply=supply,
               instantaneous_fe=1/(1+loss+competition), fe_ceiling=1/(1+loss),
               j_nh3=1/((1+kn)/supply+kh), cumulative_fe_bound=recovered/(1+loss))
    if any(q is not None for q in (Q_N, Q_tot, Q_rec)):
        if any(q is None for q in (Q_N, Q_tot, Q_rec)):
            raise ValueError("provide Q_N, Q_tot and Q_rec together")
        fixed = _param(Q_N, "Q_N", _POS)
        total = _param(Q_tot, "Q_tot", _POS)
        product = _param(Q_rec, "Q_rec", _NONNEG)
        if total.lower < ((1+loss)*fixed).upper or product.upper > (recovered*fixed).lower:
            raise ValueError("charge box violates the finite inventory bounds")
        obs["cumulative_fe"] = product/total

    rising, falling = _param(a1, "a1", _POS), _param(a2, "a2", _POS)
    weight = _share(rising, falling)

    def weighted(x, y):
        # Evaluate both endpoints of the *same* coefficient of interpolation.
        return hull((1-w)*iv(x)+w*iv(y) for w in (weight.lower, weight.upper))

    v0 = weighted(b1, b2)
    mu, polar, ph = weighted(mu1, mu2), weighted(alpha1, alpha2), weighted(c1, c2)
    dm, da, dc = mu-iv(mu_eq), polar-iv(alpha_eq), ph-iv(c_eq)
    field, acidity = iv(E), iv(delta_pH)

    def shift(dipole, polarizability, coefficient):
        return -iv(dipole)*field-iv(polarizability)*field**2/2+iv(coefficient)*acidity

    difference = iv(b2)-iv(b1)+shift(iv(mu2)-iv(mu1), iv(alpha2)-iv(alpha1), iv(c2)-iv(c1))
    # Subtract the equilibrium response before evaluating at the field box,
    # preserving exact common-mode cancellation even for uncertain E and pH.
    net_shift = shift(dm, da, dc)
    invariant = I(int(dm == da == dc == O), int(all(x.contains(0) for x in (dm, da, dc))))
    obs.update(mu_eff=mu, alpha_eff=polar, c_eff=ph,
               delta_mu_net=dm, delta_alpha_net=da, delta_c_net=dc,
               volcano_x=difference/(rising+falling), volcano_minimum=v0+shift(mu, polar, ph),
               volcano_baseline=v0, equilibrium_potential=iv(U_eq0)-shift(mu_eq, alpha_eq, c_eq),
               overpotential_shift=net_shift, overpotential_floor=iv(U_eq0)+v0+net_shift,
               overpotential_invariant=invariant)
    obs.update(bounded_field_optimum(delta_mu_net=dm, delta_alpha_net=da, E_max=E_max))

    obs.update(hydride_imide_amide_cycles())
    g1, g2 = iv(delta_g1), iv(delta_g2)
    worst = I(max(g1.lower, g2.lower), max(g1.upper, g2.upper))
    convert, regenerate = iv(delta_g_convert), iv(delta_g_regenerate)
    stages = (g1, convert, regenerate)
    worst_amide = I(max(g.lower for g in stages), max(g.upper for g in stages))
    coverage = _param(theta, "theta", _UNIT)
    saturation = _param(lambda_, "lambda_", _POS)
    amplitude = _param(delta_phi_max, "delta_phi_max", _POS)
    coupling = _param(gamma, "gamma", _POS)
    phi = amplitude*hull(x/(1+saturation*x) for x in (coverage.lower, coverage.upper))
    obs.update(looping_max_delta_g=worst, looping_exergonic=_positive(-worst),
               imide_stage_sum=g1+g2, imide_amide_stage_sum=g1+2*convert+2*regenerate,
               imide_amide_max_delta_g=worst_amide, imide_amide_exergonic=_positive(-worst_amide),
               delta_phi=phi, delta_phi_second_derivative=-2*saturation*amplitude/(1+saturation*coverage)**3,
               apparent_ea=iv(Ea0)-coupling*phi, ea_lower_bound=iv(Ea0)-coupling*amplitude/(1+saturation))
    return obs


def _ensemble(beta, barriers, weights, weight_derivatives):
    energies = tuple(map(iv, barriers))
    w = tuple(_param(x, "weight", _POS) for x in weights)
    dw = (O,)*len(w) if weight_derivatives is None else tuple(map(iv, weight_derivatives))
    if not energies or len(energies) != len(w) or len(dw) != len(w):
        raise ValueError("expected matching nonempty barriers, weights and weight derivatives")

    factors = [exp_interval_pos(rounded(-beta*e)) for e in energies]
    rates = [x*y for x, y in zip(w, factors)]
    total = sum(rates, O)

    def mean(values):
        average = sum((v*r for v, r in zip(values, rates)), O)/total
        return average.intersect(hull(values))

    energy = mean(energies)
    # For two separated barriers, the sum of their squared deviations
    # from any common mean is at least half their squared separation.
    # This gives a positive lower bound even when the mean spans both.
    separation = max(Q(0), max(e.lower for e in energies)-min(e.upper for e in energies))
    least_weight = min(r.lower for r in rates)/iv(total.upper)
    lower = least_weight*iv(separation)**2/2
    upper = iv(hull(energies).width)**2/4
    variance = O
    if len(energies) > 1:
        deviations = [(e-energy)**2 for e in energies]
        variance = mean(deviations).intersect(I(lower.lower, upper.upper))
    # p_i w'_i / w_i = w'_i exp(-beta E_i) / total. Cancel w_i first.
    shift = -sum((d*x for d, x in zip(dw, factors)), O)/total
    shift = shift.intersect(hull(-d/x for d, x in zip(dw, w)))
    return dict(ensemble_rate=total, mean_barrier=energy, variance=variance,
                d_mean_barrier_d_beta_fixed_weights=-variance,
                log_rate_curvature_fixed_weights=variance,
                bonati_shift=shift, apparent_ea=energy+shift)


@_model
def evaluate_subsurface_and_ensemble(
    *, k_in=1, k_out=1, theta_s=Q(1, 2), theta_b=None, scale=1,
    C_s=1, r=1, J=1, t=1, beta=1, barriers=(1, 2), weights=(1, 1),
    weight_derivatives=None,
) -> dict[str, I]:
    """Steady exchange, fixed-unlabeled-reservoir response and site ensemble.

    If theta_b is supplied, evaluate the flux residual at that coverage.
    Otherwise use the exact steady branch. weight_derivatives are dw_i/d beta
    at the evaluation point. The variance identities hold with weights fixed.
    bonati_shift is a model contribution from the log weight derivatives.
    The reported high-minus-low free-energy barrier alone cannot determine them.
    """
    kin, kout = _param(k_in, "k_in", _POS), _param(k_out, "k_out", _POS)
    s = _param(scale, "scale", _POS)
    surface = _param(theta_s, "theta_s", _INTERIOR)
    ratio = kin/kout
    odds = ratio*surface/(1-surface)
    equilibrium = 1/(1+1/odds)
    # The same scale multiplies both rates. Intersect with the analytically
    # cancelled ratio to remove dependency inflation for uncertain scales.
    scaled_ratio = ((s*kin)/(s*kout)).intersect(ratio)
    scaled_odds = scaled_ratio*surface/(1-surface)
    if theta_b is None:
        bulk, flux = equilibrium, O
    else:
        bulk = _param(theta_b, "theta_b", _INTERIOR)
        flux = kin*surface*(1-bulk)-kout*bulk*(1-surface)
    obs = dict(exchange_ratio=ratio, equilibrium_bulk_odds=odds, theta_b=bulk,
               theta_b_equilibrium=equilibrium, net_flux=flux, scaled_net_flux=s*flux,
               scaled_theta_b_equilibrium=1/(1+1/scaled_odds))

    capacity = _param(C_s, "C_s", _POS)
    rate, exchange = _param(r, "r", _POS), _param(J, "J", _POS)
    time = _param(t, "t", _NONNEG)
    age = time/capacity
    ceiling = _share(rate, exchange)
    baseline = 1-exp_interval_pos(rounded(-rate*age))

    def response(feed, dilution, duration):
        # Increasing with feed and duration, decreasing with exchange.
        combined = iv(feed)+dilution
        survival = exp_interval_pos(rounded(-combined*duration))
        return feed/combined*(1-survival)

    labelled = response(rate.lower, exchange.upper, age.lower).hull(
        response(rate.upper, exchange.lower, age.upper))
    # Integrate r exp(-r u) (1-exp(-J u)) from 0 to age. The integrand
    # lies between r J u exp(-(r+J) age) and r J u, even at short times.
    leading = rate*exchange*age**2/2
    lower = leading*exp_interval_pos(rounded(-(rate+exchange)*age))
    dilution = (baseline-labelled).intersect(I(lower.lower, min(1, leading.upper)))
    obs.update(initial_slope=rate/capacity, baseline_initial_slope=rate/capacity,
               x_s=labelled, x_0=baseline, x_s_limit=ceiling,
               dilution=dilution)
    obs.update(_ensemble(_param(beta, "beta", _POS), barriers, weights, weight_derivatives))
    return obs


def _wigner_coefficients(c_H, c_D):
    heavy = _param(c_D, "c_D", _POS)
    light = _param(c_H, "c_H", _POS)
    if light.lower <= heavy.upper:
        raise ValueError("require c_H > c_D throughout the box")
    return light, heavy


def _wigner_factor(square, c):
    return 1 + c*square


@_model
def wigner_secant_shift(*, beta1, beta2, c):
    """Single-isotopologue correction subtracted from a bare activation energy.

    NH and ND have distinct temperature windows. Take the two log-factor
    secants separately before differencing the apparent energies. c=0
    recovers the classical model.
    """
    b1 = _param(beta1, "beta1", _POS)
    b2 = _param(beta2, "beta2", _POS)
    if b1.upper >= b2.lower:
        raise ValueError("require ordered, separated inverse temperatures")
    coefficient = _param(c, "c", _NONNEG)
    y1, y2 = (log_positive(_wigner_factor(b**2, coefficient)) for b in (b1, b2))
    return (y2-y1)/(b2-b1)


def _wigner(beta, light, heavy):
    square = beta**2
    # Q_W increases in beta and c_H and decreases in c_D.
    def ratio(b2, ch, cd):
        return _wigner_factor(iv(b2), ch)/_wigner_factor(iv(b2), cd)
    q = ratio(square.lower, light.lower, heavy.upper).hull(
        ratio(square.upper, light.upper, heavy.lower))
    denominator = _wigner_factor(square, light)*_wigner_factor(square, heavy)
    margin = 1-(light+heavy)*square-3*light*heavy*square**2
    first = 2*(light-heavy)*beta/denominator
    second = 2*(light-heavy)*margin/denominator**2
    return dict(Q_W=q, wigner_log_derivative=first, wigner_log_second_derivative=second,
                convexity_margin=margin, wigner_strictly_convex=_positive(margin),
                wigner_small_beta_domain=_positive(1-3*light*square))


@_model
def evaluate_multimode_kie(
    *, beta=1, c_H=Q(1, 10), c_D=Q(1, 20), modes=(0,), anharmonic_shift=0,
    ln_A=0, betas=None, beta_max=None,
) -> dict[str, I]:
    """H/D rate ratio with signed mode energies and an optional ordered triple.

    The product of mode factors is evaluated by adding exponents first.
    The D-minus-H apparent barrier difference is the local log-ratio slope
    in beta. The single-point Wigner law also applies outside its convex domain.
    """
    b = _param(beta, "beta", _POS)
    light, heavy = _wigner_coefficients(c_H, c_D)
    obs = _wigner(b, light, heavy)
    zpe = sum(map(iv, modes), O)
    energy = zpe+iv(anharmonic_shift)
    semi = iv(ln_A)+b*energy
    ratio = exp_interval_pos(rounded(semi))
    obs.update(delta_E_zpe=zpe, zpe_product=exp_interval_pos(rounded(b*zpe)),
               log_kie_semiclassical=semi, kie_semiclassical=ratio,
               log_kie=semi+log_positive(rounded(obs["Q_W"])), kie_H_D=ratio*obs["Q_W"],
               delta_ea_kie_D_minus_H=energy+obs["wigner_log_derivative"])
    if betas is not None:
        obs.update(three_temperature_secants(betas=betas, c_H=light, c_D=heavy,
                                            ln_A=ln_A, delta_E_zpe=energy, beta_max=beta_max))
    elif beta_max is not None:
        raise ValueError("beta_max requires an ordered triple of betas")
    return obs


@_model
def single_temperature_kie_fit(
    *, beta, r0, rho, modes=(), anharmonic_shift=0, Q_t=1,
) -> dict[str, I]:
    """Construct both fits to the same H rate and inverse H/D ratio.

    Normalize K_N p_N = 1 and use a hydrogen load s = sqrt(K_H p_H).
    The pure rate is 2 k_d/(2+s)^2, the assisted rate 2 k_a s/(2+s)^2.
    A free signed mode acts on K_H/K_D in the first fit and on k_a,H/k_a,D
    in the second. Each absorbs the specified spectator and tunneling factors.
    """
    b = _param(beta, "beta", _POS)
    target = _param(r0, "r0", _POS)
    inverse = _param(rho, "rho", _INTERIOR)
    tunnel = _param(Q_t, "Q_t", _POS)
    background = sum(map(iv, modes), O)+iv(anharmonic_shift)
    # Choose the D load equal to one for the pure fit: 9/(2+s)^2 = rho.
    s = sqrt_interval(9/inverse)-2
    kd = 9*target/(2*inverse)
    ka = kd/s

    def fit(log_target):
        free_mode = (log_target-log_positive(tunnel))/b-background
        factor = tunnel*exp_interval_pos(rounded(b*(background+free_mode)))
        return free_mode, factor

    equilibrium, adsorption = fit(2*log_positive(s))
    transition, activation = fit(log_positive(inverse))
    d_load = sqrt_interval(s**2/adsorption)
    return dict(hydrogen_load=s, pure_prefactor=kd, assisted_prefactor=ka,
                equilibrium_free_mode=equilibrium, transition_state_free_mode=transition,
                K_H_over_K_D=adsorption, k_H_over_k_D=activation,
                pure_rate_H=2*kd/(2+s)**2, assisted_rate_H=2*ka*s/(2+s)**2,
                pure_kie=((2+d_load)/(2+s))**2, assisted_kie=activation)


@_model
def invert_two_temperature_kie(*, beta1, beta2, y1, y2) -> dict[str, I]:
    """Invert y = ln(KIE) = ln(A) + beta delta_E_zpe in either order."""
    b1, b2 = _param(beta1, "beta1", _POS), _param(beta2, "beta2", _POS)
    if not b1.is_disjoint(b2):
        raise ValueError("two distinct inverse temperatures required throughout the box")
    energy = (iv(y2)-iv(y1))/(b2-b1)
    intercept = (b2*iv(y1)-b1*iv(y2))/(b2-b1)
    return dict(ln_A=intercept, delta_E_zpe=energy)


@_model
def three_temperature_secants(
    *, betas, c_H, c_D, ln_A=0, delta_E_zpe=0, beta_max=None,
) -> dict[str, I]:
    """Adjacent log-KIE secants inside the full strict Wigner convexity domain."""
    b1, b2, b3 = (_param(b, "beta", _POS) for b in betas)
    if not (b1.upper < b2.lower and b2.upper < b3.lower):
        raise ValueError("require ordered, separated beta1 < beta2 < beta3")
    end = iv(b3.upper) if beta_max is None else _param(beta_max, "beta_max", _POS)
    if b3.upper > end.lower:
        raise ValueError("beta3 exceeds beta_max")
    light, heavy = _wigner_coefficients(c_H, c_D)
    if _wigner(end, light, heavy)["convexity_margin"].lower <= 0:
        raise ValueError("Wigner log curvature must be strictly positive through beta_max")

    energy, intercept = iv(delta_E_zpe), iv(ln_A)
    logs = [log_positive(rounded(_wigner(b, light, heavy)["Q_W"])) for b in (b1, b2, b3)]
    left = (logs[1]-logs[0])/(b2-b1)
    right = (logs[2]-logs[1])/(b3-b2)
    # A common intercept and slope cancel. The second divided difference
    # equals f''(xi)/2 for some xi between beta1 and beta3. This retains a
    # strict gap even if the rounded logarithms or the two slopes overlap.
    curvature = _wigner(I(b1.lower, b3.upper), light, heavy)["wigner_log_second_derivative"]
    gap = (right-left).intersect(curvature*(b3-b1)/2)
    if gap is None:
        raise ArithmeticError("inconsistent secant enclosures")
    ys = [intercept+energy*b+y for b, y in zip((b1, b2, b3), logs)]
    # Both semiclassical slopes reduce algebraically to the same energy.
    # Subtracting separately rounded intervals here would lose this identity.
    return dict(log_kie_1=ys[0], log_kie_2=ys[1], log_kie_3=ys[2],
                semi_secant_12=energy, semi_secant_23=energy, semi_secant_gap=O,
                wigner_secant_12=energy+left, wigner_secant_23=energy+right,
                wigner_secant_gap=gap)
