"""Wave 1 graph, interval, independent numerical and v0.3 compatibility checks."""

from collections import Counter
from dataclasses import replace
from fractions import Fraction as Q
import math
from pathlib import Path
import sys
import tempfile

import numpy as np
from scipy.optimize import brentq, root

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from formalchemgen import check_interval_encloses_nominal, predict_interval, screen_mechanism, simulate_mechanism
from formalchemgen.discover import generate_her_candidates, generate_oer_candidates, generate_reactor_candidates
from formalchemgen.krawczyk_interval import (
    MULTIPLE, UNIQUE, UNKNOWN, ZERO, Budget, I, SurfaceSystem, exp_interval_pos, exp_rat_bounds,
    iv, mid, peng_robinson, rounded, solve_frumkin, solve_pr_cubic, solve_surface, sqrt_interval,
)
from formalchemgen.lab_bridge import export_mechanism_ref, lab_canonical_sha256
from formalchemgen.mutate import addition
from formalchemgen.nh3_electro_models import (
    ALLOY, ASSOCIATIVE, BULK, DISSOCIATIVE, build_nh3_electro, evaluate_electro,
    generate_nh3_electro_candidates, mutate_lih_competition,
)
from formalchemgen.nh3_thermal_models import (
    ALTERNATING, ASSISTED, DIRECT, DISTAL, ELECTRIDE, PURE, TRANSIENT, VACANCY,
    build_nh3_thermal, compose_mvk_branch_by_crossover, compose_parallel_cleavage_by_addition,
    equilibrium_kp, evaluate_thermal, generate_nh3_thermal_candidates, mutate_frumkin_interaction_by_substitution,
    parent_kind, site_pools,
)
from formalchemgen.schema import (
    CHECK_SCREEN_SIMPLEX_STRUCTURE, CHECK_SCREEN_Z3_LINEAR_FEASIBILITY, STATUS_SCREEN_FEASIBLE,
    STATUS_SIM_PASSED, LinearBound, Species, required_theorems_for_mechanism, spec_parameters,
    spec_with_updates, structural_sha256,
)
from formalchemgen.sim_multidomain import nh3_pr_reference


def legacy():
    # v0.3.0 (a5cf0c8), including every generator output and its full default @1
    # ref (graph_sha256, spec_sha256, required theorems and sibling_repo_ref).
    for factory, digest in (
        (generate_her_candidates, "7d01c362f75624468f7214ffec6a8dd3d2873bbc435d36d1d6331fe04ae4afbb"),
        (generate_oer_candidates, "f7b52146abd953ac813840a19c69dc5fc70b028715b233a5d907b7b8ac95d2e9"),
        (generate_reactor_candidates, "7f94dbbb07a43980c1c37f8c0b64f5bc4241916cf4286a659b362f36bf09f74e"),
    ):
        records = [[export_mechanism_ref(g), structural_sha256(g)] for g in factory()]
        assert all(r["sibling_repo_ref"] == "FormalChemGen@0.3.0" for r, _ in records)
        assert lab_canonical_sha256(records) == digest, factory.__name__


def cycle(graph):
    spec = graph.kinetic_spec
    thermal = spec.family == "nh3_thermal"
    kind = parent_kind(spec)
    expected = {"N2": -1, "NH3": 2}
    if thermal:
        expected.update(H2=-3)
        multiplicity = {
            PURE: {"R3": 2}, ASSISTED: {}, DISTAL: {"R6": 2}, ALTERNATING: {},
            DIRECT: {"R2": 2}, VACANCY: {}, ELECTRIDE: {"R2": 2, "R4": 2, "R5": 2},
        }[kind]
        multiplicity = dict(multiplicity, R1=3)
    else:
        expected.update(H_plus=-6, e_minus=-6)
        multiplicity = {"E4": 2} if kind == DISSOCIATIVE else {}
    net = Counter()
    pools = site_pools(graph)
    for step in graph.all_reactions():
        column = Counter(dict(step.products))
        column.subtract(dict(step.reactants))
        for pool in pools:
            assert sum(column[s] for s in pool) == 0, (graph.name, step.name, pool)
        if step.name in ("HER", "H1", "H2", "S1"):
            continue
        for s, count in column.items():
            net[s] += count*multiplicity.get(step.name, 1)
    assert {s: x for s, x in net.items() if x} == expected, (graph.name, net)


def graphs():
    thermal, electro = generate_nh3_thermal_candidates(), generate_nh3_electro_candidates()
    assert len(thermal) == 8 and len(electro) == 4
    for g in (*thermal, *electro, *generate_nh3_electro_candidates(frozen_names=True)):
        assert screen_mechanism(g).status == STATUS_SCREEN_FEASIBLE, g.name
        assert len(required_theorems_for_mechanism(g)) == 7
        assert spec_with_updates(g.kinetic_spec, dict(spec_parameters(g.kinetic_spec))) == g.kinetic_spec
        cycle(g)
        sim = simulate_mechanism(g)
        assert sim.status == STATUS_SIM_PASSED, g.name
        prediction = predict_interval(g)
        assert prediction.observable_unit in ("1", "s^-1")
        assert check_interval_encloses_nominal(g, prediction, sim), g.name
    for branch, base in (("direct_split", thermal[4]), ("distal_m1", thermal[5])):
        transient = build_nh3_thermal(TRANSIENT, branch=branch)
        assert transient.all_reactions() == base.all_reactions()
        cycle(transient)
        rate = predict_interval(transient, operating_conditions={"p_H2": 0})
        assert rate.model_lower > 0 if branch == "direct_split" else rate.model_upper == 0
        label = predict_interval(transient, observable="lattice_n15_fraction")
        assert 0 < label.model_lower <= label.model_upper <= 1
    for kind in (PURE, ASSISTED):
        graph = build_nh3_thermal(kind, weak_nitrogen=True, p_H2=0)
        obs = evaluate_thermal(graph).observables
        assert "tof_nh3" not in obs
        assert obs["nier_zero_h2_rate"].lower > 0 if kind == PURE else obs["nier_zero_h2_rate"].upper == 0


def mutations():
    pure, _, _, _, direct, distal, cage, _ = generate_nh3_thermal_candidates()
    children = (compose_parallel_cleavage_by_addition(pure),
                mutate_frumkin_interaction_by_substitution(cage, 3),
                compose_mvk_branch_by_crossover(direct, distal),
                mutate_lih_competition(build_nh3_electro(BULK), Q(1, 10**7)))
    for g in children:
        assert screen_mechanism(g).status == STATUS_SCREEN_FEASIBLE
        assert simulate_mechanism(g).status == STATUS_SIM_PASSED
    assert "NH_lat" in site_pools(children[2])[1]
    assert children[2].kinetic_spec.branch == "distal_m1"
    assert predict_interval(children[0]).model_lower > predict_interval(pure).model_upper
    try:
        addition(direct, replace(direct.node_map()["R3"], node_id="other"), (),
                 new_species=(Species("unknown", "surface", (), 1, 0),))
    except ValueError as exc:
        assert "site pools" in str(exc)
    else:
        raise AssertionError("unassigned site accepted")
    # Swap a metal vacancy for a lattice vacancy while retaining total sites,
    # atoms and charge.
    node = direct.node_map()["R2"]
    step = replace(node.reactions[0], products={"NH3": 1, "V_N": 2, "*": 2})
    bad = replace(direct, nodes=tuple(replace(n, reactions=(step,)) if n == node else n for n in direct.nodes))
    assert screen_mechanism(bad).failed_check_id == CHECK_SCREEN_SIMPLEX_STRUCTURE
    coverage = direct.node_map()["coverage"]
    outputs = tuple(replace(p, bounds=LinearBound(0, 0)) if p.carrier in site_pools(direct)[1] else p
                    for p in coverage.outputs)
    bad = replace(direct, nodes=tuple(replace(n, outputs=outputs) if n == coverage else n for n in direct.nodes))
    assert screen_mechanism(bad).failed_check_id == CHECK_SCREEN_Z3_LINEAR_FEASIBILITY


def adsorption():
    e = exp_rat_bounds(-30, max_den=10**12)
    assert 0 < e.lower < Q(math.exp(-30)) < e.upper and e.width/e.lower < Q(1, 10**9)
    for x in (0, 2, Q(1, 9)):
        sq = sqrt_interval(x)
        assert sq.lower**2 <= x <= sq.upper**2
    for s in (1, 10):
        for a in (iv(4), I(2, 6)):
            r = solve_frumkin(s, a)
            assert r.status == "certified" and r.wrapping_width_upper < Q(1, 10**13)
            assert r.image_width.lower > 0 if a.width else r.image_width == iv(0)
            if a.width:
                assert len(r.cells) == 128 and r.order_partition.width < r.order_direct.width
            for x in (a.lower, a.upper):
                h = brentq(lambda t: t*math.exp(float(x)*t)-s*(1-t), 0., 1., xtol=1e-15)
                assert float(r.theta.lower)-1e-15 <= h <= float(r.theta.upper)+1e-15
    assert solve_frumkin(1, -4).status == UNKNOWN
    # At a = -3, h = 2/3 the residual slope is 1/10 - exp(-2) < 0.
    assert solve_frumkin(Q(1, 10), -3).status == UNKNOWN
    assert solve_frumkin(1, 0).theta == iv(Q(1, 2))


def central(fn, p):
    columns = []
    for q in range(len(p)):
        high, low = p.copy(), p.copy()
        high[q] *= math.exp(1e-5)
        low[q] *= math.exp(-1e-5)
        columns.append((fn(high)-fn(low))/2e-5)
    return np.array(columns).T


def gas():
    for pressure in (Q(300), Q("303.975")):
        p = [pressure*y for y in (Q(19, 80), Q(57, 80), Q(1, 20))]
        fp = list(map(float, p))
        Z, logs = nh3_pr_reference(fp)
        deriv = central(lambda x: nh3_pr_reference(x)[1], fp)
        for kij in (iv(0), I(Q(-1, 20), Q(1, 20))):
            pr = peng_robinson(p, kij=kij)
            assert pr.status == UNIQUE and pr.z.lower > 0 and pr.g_Z.lower > 0
            for x, ref, tolerance in [(pr.Z, Z, 1e-14),
                                       *((v, math.exp(l), 1e-14) for v, l in zip(pr.phi, logs)),
                                       *((v, f, 1e-9) for row, d in zip(pr.dlogphi_dlogP, deriv)
                                         for v, f in zip(row, d))]:
                if kij.width:
                    assert x.contains(Q(ref))
                else:
                    assert abs(float(mid(x))-ref) < tolerance and float(x.width) < tolerance
        graph = build_nh3_thermal(DISTAL, use_pr=True, p_N2=p[0]*100000,
                                  p_H2=p[1]*100000, p_NH3=p[2]*100000)
        assert simulate_mechanism(graph).status == STATUS_SIM_PASSED


def multiphase():
    z, B, eps = Q(1, 42), Q(1, 63), Q(1, 10**18)
    A = -3*z*z-2*(4*B-1)*z-2*B*B+4*B
    c, d = 4*B-1, A+2*B*B-4*B
    assert ((z+c)*z+d)*z-2*B*B == (3*z+2*c)*z+d == 0
    for a, b, three in ((Q(1, 10), Q(1, 100), True), (A, B, False), (A+eps, B, True),
                        (I(A-eps, A+eps), B, False)):
        result = solve_pr_cubic(a, b)
        assert result.status == "inconclusive_multiphase" and result.Z is None and not result.phi
        assert result.three_positive_roots_proved == three and result.possible_singular_root != three


def reference(a, rate, s):
    def solve(p):
        scale = s*math.sqrt(p[1])

        def residual(x):
            h, n = x
            v = 1-h-n
            return h*math.exp(a*h)-scale*v, n*(h+scale/8)-rate*p[0]*v*v*math.exp(-4*h)

        sol = root(residual, [.3 if s == 1 else .55, 1e-5], tol=1e-12)
        h, n = sol.x
        assert sol.success and max(abs(sol.fun)) < 1e-11 and h > 0 and n > 0 and h+n < 1
        return (h, n), math.log(rate*p[0])+2*math.log(1-h-n)-4*h

    return solve([1., 1.])[0], central(lambda p: solve(p)[1], [1., 1.])


def surface_model(s):
    rate = rounded(Q(15, 10**6)*exp_interval_pos(I(-5000, 5000)/(Q("8.314462618")*673)))
    return SurfaceSystem(s, rate, I(2, 6))


def surfaces():
    for s in (1, 3, 10):
        r = solve_surface(surface_model(s))
        assert r.status == "certified" and r.state_cover_complete, (s, r.status, r.reason)
        assert r.counts[ZERO] and r.counts[UNIQUE] == 96 and not r.counts[UNKNOWN]+r.counts[MULTIPLE]
        assert len({(x.a_HH, x.rate) for x in r.records if x.root}) == 96
        assert any(x.state[1].contains(0) for x in r.records)
        for leaf in r.records:
            if leaf.root_count_status == ZERO:
                assert leaf.separating_interval and not leaf.separating_interval.contains(0)
                continue
            assert leaf.det_Y and 0 <= leaf.rho < 1 and sum(x.upper for x in leaf.state) < 1
            assert all(x.lower < k.lower <= k.upper < x.upper for x, k in zip(leaf.state, leaf.root))
            state, fd = reference(float(mid(leaf.a_HH)), float(mid(leaf.rate)), s)
            assert all(x.contains(Q(v)) for x, v in zip(leaf.root, state))
            assert all(x.contains(Q(v)) for x, v in zip(leaf.orders, fd))
            assert leaf.orders[2] == iv(0)
        print(f"  sqrt(p_H2)={s}  {r.counts[UNIQUE]}/96 SciPy state and order enclosures, {r.counts[ZERO]} excluded")


def budgets():
    for budget, reason in ((Budget(max_bits=256), "bit_budget"), (Budget(max_leaves=2), "max_leaves"),
                           (Budget(max_depth=1), "max_depth"), (Budget(max_wall_sec=0), "wall_clock")):
        result = solve_surface(surface_model(1), budget=budget)
        assert result.status.startswith(UNKNOWN) and result.reason == reason, result
        assert not result.orders and not result.observables and not result.theta
    assert solve_pr_cubic(1, 1, budget=Budget(max_bits=16)).status == UNKNOWN
    assert not solve_frumkin(1, I(2, 6), budget=Budget(max_leaves=2)).observables
    try:
        predict_interval(build_nh3_thermal(PURE), operating_conditions={"p_H2": 0})
    except ArithmeticError as exc:
        assert "inconclusive" in str(exc)
    else:
        raise AssertionError("unresolved surface produced an observable")


def thermal_orders():
    for t, reference in ((673, "0.000180430"), (Q("673.15"), "0.000179680")):
        kp = equilibrium_kp(t)
        assert kp.contains(Q(reference)) and kp.width <= Q("1e-9")
    direct = build_nh3_thermal(DIRECT, K_V=Q(1, 2000), a_HH=0, p_NH3=100)
    distal = build_nh3_thermal(VACANCY, K_V=Q(1, 500), a_HH=0, p_NH3=100)
    for product in (10000, I(100, 10000)):
        refused = evaluate_thermal(direct, {"p_NH3": product})
        assert refused.status == UNKNOWN and refused.thermodynamic_regime == "decomposition_or_equilibrium"
        assert not refused.observables
    # Exactly touching the upper approach bound also rejects a synthesis claim.
    boundary = evaluate_thermal(direct, {"p_N2": Q(100000, 10**6)/equilibrium_kp(673).lower})
    assert boundary.reason == "decomposition_or_equilibrium" and not boundary.observables
    first, second = (evaluate_thermal(g).observables for g in (direct, distal))
    assert first["beta_H2"] == second["beta_H2"]
    assert second["gamma_NH3"] == first["gamma_NH3"]+Q(1, 3)
    ratio = first["beta_eq"]
    shift = ratio/(1-ratio)
    assert first["alpha_N2"] == 1+shift and first["beta_H2"] == first["rho_NIER"]+3*shift
    assert first["gamma_NH3"] == -Q(2, 3)-Q(1, 1001)-2*shift
    assert first["tof_nh3"] == 2*first["nier_zero_h2_rate"]*(1-ratio)
    for g in (build_nh3_thermal(DIRECT, vacancy_order=2), build_nh3_thermal(ELECTRIDE, K_cage=2),
              build_nh3_thermal(ASSISTED, weak_nitrogen=True), build_nh3_thermal(PURE, K_H_over_K_D=2)):
        assert simulate_mechanism(g).status == STATUS_SIM_PASSED
    assert evaluate_thermal(build_nh3_thermal(ELECTRIDE, K_cage=2)).observables["phi_H_minus"] == iv(Q(2, 3))


def electrochemistry():
    for kind in (BULK, ALLOY):
        dry = evaluate_electro(build_nh3_electro(kind, c_SEI=0, U=Q("-0.55"))).observables
        assert dry["j_nrr"] == dry["j_her"] == dry["nh3_yield_rate"] == iv(0)
        assert "faradaic_efficiency" not in dry
    for u in (0, Q("-0.1")):
        diss, assoc = [evaluate_electro(build_nh3_electro(k, U=u)).observables
                       for k in (DISSOCIATIVE, ASSOCIATIVE)]
        assert 0 < diss["j_nrr"].upper < assoc["j_nrr"].lower
        assert diss["j_her"] == assoc["j_her"]
    bulk = build_nh3_electro(BULK, U=Q("-0.55"))
    loss = evaluate_electro(bulk).observables
    assert loss["eta_loss"] == iv(Q(2, 25)) and loss["f_loss"] == iv(Q(2, 27))
    assert loss["fe_ceiling"] == iv(Q(25, 27)) and loss["faradaic_efficiency"].upper < Q(25, 27)
    band = predict_interval(bulk, operating_conditions={"U": I(Q("-0.56"), Q("-0.54"))})
    assert 0 < band.model_lower <= band.model_upper < Q(25, 27) < Q(94, 100)
    assert I(band.model_lower, band.model_upper).is_disjoint(I(Q(94, 100), 1))
    last = Q(1)
    for flux in (0, Q(1, 10**7), Q(1, 10**6)):
        obs = evaluate_electro(bulk, {"r_LiH": flux}).observables
        assert obs["j_lih"] == iv(2*96485*flux)
        assert obs["faradaic_efficiency"].upper < last
        last = obs["faradaic_efficiency"].lower
    alloy = build_nh3_electro(ALLOY, U=Q(1, 50), r_LiH=Q(1, 10**8))
    obs = evaluate_electro(alloy).observables
    assert obs["underpotential_shift"].lower > Q(1, 50)
    assert min(obs[key].lower for key in ("j_nrr", "j_her", "j_lih", "faradaic_efficiency")) > 0
    assert evaluate_electro(alloy, {"k_alloy": 0}).observables["faradaic_efficiency"] == iv(0)
    assert evaluate_electro(alloy, {"U": 1}).observables["j_nrr"] == iv(0)
    assert predict_interval(alloy, observable="nh3_yield_rate").observable_unit == "mol*m^-2*s^-1"


def experimental_bounds():
    from examples.nh3_falsification import run_nh3_falsification as ex
    src = ex.read(ex.HERE / "sources/obs_andersen2019_aq_enrr_fe_upper.excerpt.json")
    charge = Q(src["protocol"]["assumed_charge_min_C"])
    nmol = Q(src["protocol"]["nh3_moles_nmol_upper"])
    assert charge == Q("1.275") and nmol >= Q("4.403734")
    assert 3*96485*nmol/10**9/charge < Q("0.001")
    with tempfile.TemporaryDirectory() as directory:
        designs = ex.experiment_designs(Path(directory))
    gamma = designs["gamma_high_precision"]
    rows = gamma["grid_orders"]
    hs, ns = ({r[key] for r in rows} for key in ("p_H2_Pa", "p_NH3_Pa"))
    assert len(hs)*len(ns) == len(rows) == len({(r["p_H2_Pa"], r["p_NH3_Pa"]) for r in rows})
    assert min(len(hs), len(ns)) >= 2
    graph = ex.calibrated_pair()[0]
    corners = [evaluate_thermal(graph, dict(p_H2=h, p_NH3=a)).observables["beta_eq"].upper
               for h in (min(hs), max(hs)) for a in (min(ns), max(ns))]
    assert max(corners) == Q(gamma["max_Q_over_Kp"]) < Q("0.10")
    nier = designs["transient_nier"]
    assert nier["exchange_time_s"] == 600 and nier["vacancy_order"] == gamma["vacancy_order"]
    direct, distal = nier["exchange_rate_s_inv"][0]
    assert Q(direct[0]) >= Q("0.001") and 0 < Q(distal[1]) < Q(direct[0])
    print(f'  max Q/Kp={float(max(corners)):.8g}, direct exchange >= {float(Q(direct[0])):.8g} s^-1')


if __name__ == "__main__":
    cases = (legacy, graphs, mutations, adsorption, gas, multiphase, budgets, thermal_orders,
             electrochemistry, experimental_bounds, surfaces)
    for case in cases:
        case()
        print(f"{case.__name__}: matched", flush=True)
    print(f"{len(cases)}/{len(cases)} groups matched")
