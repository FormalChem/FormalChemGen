"""Rebuild the NH3 evidence matrix and experiment designs from audited excerpts."""

import argparse
from collections import Counter
from fractions import Fraction as Q
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if __package__ in (None, ""):
    sys.path.insert(0, str(HERE.parents[1]))

from formalchemgen import (
    ModelDiscrepancySpec, ParameterIntervalSpec, RatInterval, apply_falsification_feedback,
    export_competing_ensemble, export_mechanism_ref, export_model_discrepancy_cert,
    export_parameter_intervals, lab_canonical_sha256, predict_interval, run_nh3_discovery,
    screen_mechanism, validate_lab_contract, verify_disjointness_lean_witness,
)
from formalchemgen import nh3_thermal_models as th, nh3_electro_models as el
from formalchemgen.intervals import outward_round
from formalchemgen.krawczyk_interval import UNIQUE, mid, peng_robinson, sqrt_interval
from formalchemgen.schema import OPERATING_CONDITION_PARAMS, STATUS_SCREEN_FEASIBLE, STATUS_SIM_PASSED


TREND = "bench_stoltze1988_fe_300atm_trend"
DU = "obs_du2022_linrr_highfe"
RU = "ru_frumkin_vs_h_assisted"
MVK = "mvk_high_precision_gamma"
NIER = "mvk_prereduced_transient_nier"
VERDICTS = ("falsified_hard_bound", "inconsistent_at_coverage", "consistent", "inconclusive")
SCOPES = ("point_parameter_scenario", "loss_threshold_conditional", "zero_signal_null",
          "necessity_conditional", "restricted_rate_law", "mechanism_family_unconditional")
YE_FEED = dict(T_temp=Q("673.15"), p_N2=43700, p_H2=56250, p_NH3=50)
MVK_ANCHOR = dict(T_temp=Q("673.15"), p_N2=100000, p_H2=306250, p_NH3=600)
VACANCY_ORDER = 2


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def protocol_conditions(src):
    p = src["protocol"]
    if "assumed_charge_min_C" in p:
        q = str(Q(p["assumed_charge_min_C"]))
        return {"charge_min": dict(lower=q, upper=q, unit="C")}
    flags = {}
    if "morphology" in p:
        flags["nanoparticle"] = p["morphology"] == "np"
    if "potential" in p:
        flags["above_bulk_equilibrium"] = p["potential"] == "U > U_eq_bulk"
        flags["preexisting_bulk_li"] = not p["assume_no_preexisting_bulk_li"]
    if "anode" in p:
        flags["HOR_anode"] = p["anode"] == "PtAu HOR"
    if src["source_group"] == "li2024":
        flags["diglyme"] = p["solvent"] == "diglyme"
    conditions = {k: dict(lower=str(int(v)), upper=str(int(v)), unit="1") for k, v in flags.items()}
    if "P_total" in src["conditions_si"]:
        lo, hi, unit = src["conditions_si"]["P_total"]
        conditions["P_total"] = dict(lower=str(Q(lo)), upper=str(Q(hi)), unit=unit)
    return conditions


def observation(ident, src):
    """Only instrument limits are hard bounds. Assumed envelopes carry unit coverage."""
    values = list(map(Q, src["raw_values"]))
    q = src["quantity"]
    margin = Q(src["assumed_margin"])
    spread = src["reported_plus_minus"]
    uncertainty = src["uncertainty_type"]
    if spread is not None:
        interpretation, coverage = "expanded_uncertainty", "2"
    elif uncertainty == "instrument_spec":
        interpretation, coverage = "hard_bound", None
    elif uncertainty == "assumed":
        interpretation, coverage = "standard_uncertainty", "1"
    else:
        raise ValueError(f"missing spread for {uncertainty}")
    lower, upper = min(values)-margin, max(values)+margin
    if spread is not None:
        x, = values
        radius = 2*Q(spread)
        lower, upper = max(0, (x-radius)/100), min(1, (x+radius)/100)
    elif q == "nh3_conc_ppb":
        lower = 0
    elif q == "faradaic_efficiency":
        protocol = src["protocol"]
        charge = 3*96485*Q(protocol["nh3_moles_nmol_upper"])/10**9
        if charge/Q(protocol["assumed_charge_min_C"]) >= Q(1, 1000):
            raise ValueError("Andersen charge premise insufficient")
        lower, upper = 0, Q(1, 1000)
    elif q in ("theta_N_total", "theta_NHx"):
        # The one-sided AP-XPS limits already include the calibration allowance.
        lower, upper = map(Q, src["assumed_interval_ML"])
    elif q == "lattice_n15_fraction":
        lower, upper = lower/100, upper/100
    domain = {k: dict(lower=str(Q(lo)), upper=str(Q(hi)), unit=unit)
              for k, (lo, hi, unit) in src["conditions_si"].items()}
    domain.update(protocol_conditions(src))
    record = dict(schema="observable_observation@1", observation_id=ident, quantity=q,
                  unit=src["unit"], operating_conditions=domain, value_lower=str(lower),
                  value_upper=str(upper), uncertainty_type=uncertainty,
                  bound_interpretation=interpretation, coverage_factor=coverage, dataset_doi=src["doi"],
                  dataset_license="not specified in audit", data_sha256=lab_canonical_sha256(src),
                  source=f"sources/{ident}.excerpt.json")
    validate_lab_contract(record)
    return record


def box(key, lo, hi, note, unit="1"):
    return ParameterIntervalSpec(key, lo, hi, unit, "assumed", note)


def discrepancy(q, unit, delta):
    return ModelDiscrepancySpec(delta, "observable_residual", "linear", q, unit,
                                "Single additive model allowance for this condition domain")


def calibrated_pair(beta=None, feed=MVK_ANCHOR):
    # Illustrative partial pressures. Fit the NET beta at one common point.
    # h=1/2, b_psi=-1/4, g_psi=-9/10. Invert the vacancy equilibrium
    # separately for m=0,1. Both branches share the same metal inhibition.
    n, h, a = (Q(feed[k], 100000) for k in ("p_N2", "p_H2", "p_NH3"))
    root = sqrt_interval(h)
    if root.width:
        raise ValueError("choose an anchor with rational sqrt(H2 activity)")
    approach = a**2/(n*h**3*th.equilibrium_kp(feed["T_temp"]))
    if approach.upper >= 1:
        raise ValueError("calibration outside synthesis regime")
    # For design, place the two vacancy fractions symmetrically around 1/2
    # to maximize their difference at the matched point. For Ye use its beta.
    forward_beta = Q(3, 2) if beta is None else beta-3*mid(approach/(1-approach))
    graphs = []
    for m, kind in enumerate((th.DIRECT, th.VACANCY)):
        v = 1 - (forward_beta+Q(1, 4)-Q(m, 2))*Q(2, 3*VACANCY_ORDER)
        kv = v/(1-v)*a/root.lower**3
        graphs.append(th.build_nh3_thermal(kind, K_H=1/h, a_HH=0, vacancy_order=VACANCY_ORDER,
                                           K_NH3=9/a, K_V=kv, **feed))
    return tuple(graphs)


def scenarios(ident, src):
    """First entry is the target hypothesis. Remaining entries are controls.

    Graph parameters and fitted design coordinates are hypotheses. Only the
    numerical conditions encoded in the observation are taken as measured.
    """
    group, protocol = src["source_group"], src["protocol"]
    if group == "andersen2019_choi2020":
        # Water density approximation. Area and duration are model choices.
        mass = Q(protocol["cell_mL"])/1000
        return [
            ("high_selectivity_aqueous_CHE", el.NH3_Aqueous_CHE_Associative(
                solution_mass=mass, k_N=Q("1e-5")), ()),
            ("HER_dominated_aqueous_CHE", el.NH3_Aqueous_CHE_Dissociative(
                solution_mass=mass, k_N=Q("1e-9"), k_H=Q("2e-5")), ()),
        ]
    if group == "kitano2015":
        return [
            ("weak_N_dissociation", th.NH3_PureDissociative(weak_nitrogen=True, p_NH3=0), ()),
            ("weak_N_assisted", th.NH3_HAssisted_NNH(weak_nitrogen=True, p_NH3=0), ()),
            ("cage_buffer", th.NH3_Electride_HStorage(a_HH=0, K_H=Q(1, 12), K_cage=4, p_NH3=0), ()),
        ]
    if group == "du2022":
        u = Q(protocol["applied_V_vs_apparent_Li"])
        active = (box("U", u-Q("0.01"), u+Q("0.01"), protocol["potential_model"], "V"),)
        feed = dict(U=u, a_N2=protocol["N2_bar"], duration=86400)
        return [
            ("bulk_loss_8_percent", el.NH3_LiSEI_BulkMetal(eta_loss=Q(8, 100), **feed), active),
            ("unthrottled_HER", el.NH3_LiSEI_BulkMetal(eta_loss=0, c_SEI=1, h_coeff=10, **feed), active),
            ("low_loss_alloy", el.NH3_LiSEI_UnderpotentialAlloy(eta_loss=Q(1, 50), **feed), active),
        ]
    if group in ("fu2023", "li2024"):
        # Test the *necessity* premise by its zero-supply consequence.
        # The permissive control has a free loss ratio, not a fitted FE.
        if group == "fu2023" and protocol["anode"] == "PtAu HOR":
            premise = "sacrificial_anode_required"
        elif group == "li2024" and protocol["solvent"] == "diglyme":
            premise = "THF_polymer_required"
        else:
            raise ValueError("protocol does not remove the proposed necessary condition")
        return [
            (premise, el.NH3_LiSEI_UnderpotentialAlloy(k_alloy=0),
             (box("k_alloy", 0, 0, premise + " implies no NRR supply in this protocol", "mol*m^-2*s^-1"),)),
            ("permissive_alloy", el.NH3_LiSEI_UnderpotentialAlloy(),
             (box("eta_loss", 0, 1, "Uncalibrated loss ratio"),)),
        ]
    if group == "hodgetts2026":
        if protocol["potential"] != "U > U_eq_bulk" or not protocol["assume_no_preexisting_bulk_li"]:
            raise ValueError("missing bulk deposition exclusion premise")
        # Bulk FE vanishes everywhere above threshold (certificate 7).
        # A positive offset is a design witness for the alloy, not a fit.
        offset = Q(1, 50)
        return [
            ("bulk_deposition_required", el.NH3_LiSEI_BulkMetal(U=offset), ()),
            ("alloy_window_witness", el.NH3_LiSEI_UnderpotentialAlloy(U=offset, eta_loss=Q(1, 50)), ()),
        ]
    if group == "goodwin2024":
        clean = th.NH3_PureDissociative(p_NH3=0)
        if protocol["surface"] == "Fe(210)":
            return [("zero_NHx", clean, ()), ("accumulated_NHx", th.NH3_HAssisted_NNH(A=22, p_NH3=0), ())]
        return [("N_saturated", th.NH3_AssociativeDistal(K_N2=1000, p_NH3=0), ()), ("clean", clean, ())]
    if group == "ye2020":
        key = ident.replace("gamma_nh3", "beta_h2")
        beta_src = read(HERE / "sources" / (key + ".excerpt.json"))
        if beta_src["protocol"]["morphology"] != protocol["morphology"]:
            raise ValueError("different calibration morphology")
        beta, = map(Q, beta_src["raw_values"])
        direct, distal = calibrated_pair(beta, YE_FEED)
        pair = [("matched_direct", direct, ()), ("matched_distal", distal, ())]
        if src["quantity"] == "gamma_NH3":
            return pair
        feed = dict(weak_nitrogen=True, **YE_FEED)
        return [("single_metal", th.NH3_PureDissociative(**feed), ()),
                ("single_metal_assisted", th.NH3_HAssisted_NNH(**feed), ()), *pair]
    if group == "hunter2013":
        # At zero H2, the H-dependent exchange channel realizes exactly the
        # zero-label null for an initially unlabelled lattice. No Ni/LaN inference.
        return [("zero_exchange", th.NH3_MvK_PreReduced_Transient(branch="distal_m1", p_H2=0), ()),
                ("mobile_lattice", th.NH3_MvK_PreReduced_Transient(A=Q(1, 100), p_H2=0), ())]
    if group == "dahl2000_kitano2015":
        def single(kind, k, b):
            return th.build_nh3_thermal(kind, weak_nitrogen=True, K_H=k, a_HH=0, a_TS=b, p_NH3=0)
        return [("negligible_H_competition", single(th.PURE, Q(1, 10000), 0), ()),
                ("H_poisoned_direct", single(th.PURE, Q(4, 3), 0), ()),
                ("H_poisoned_assisted", single(th.ASSISTED, 12, 2), ())]
    raise ValueError("unknown evidence group: " + group)


def _check_protocol(graph, intervals, conditions, src):
    if src["source_group"] == "andersen2019_choi2020":
        qmin = src["protocol"].get("assumed_charge_min_C")
        if qmin:
            current = predict_interval(graph, param_intervals=intervals, operating_conditions=conditions,
                                       observable="j_total")
            b = dict(current.operating_condition)
            if current.model_lower*b["area"].lower*b["duration"].lower < Q(qmin):
                raise ValueError("aqueous candidate misses the assumed charge lower bound")
    if src["source_group"] == "hodgetts2026":
        spec = graph.kinetic_spec
        if spec.U <= spec.U_eq_bulk:
            raise ValueError("not above the bulk deposition threshold")


def exclusion_scope(label, quantity):
    if label == "bulk_loss_8_percent":
        return "loss_threshold_conditional"
    if label in ("zero_exchange", "zero_NHx"):
        return "zero_signal_null"
    if label in ("sacrificial_anode_required", "THF_polymer_required", "bulk_deposition_required"):
        return "necessity_conditional"
    if quantity == "beta_H2" and label in ("weak_N_dissociation", "weak_N_assisted"):
        return "restricted_rate_law"
    return "point_parameter_scenario"


def score_observation(output, obs, src):
    ident, q, domain = obs["observation_id"], obs["quantity"], obs["operating_conditions"]
    options = scenarios(ident, src)
    graphs = [graph for _, graph, _ in options]
    report, = run_nh3_discovery(graphs, verify_certificates=False).values()
    if len(report.candidates) != len(options) or any(
            c.screen_status != STATUS_SCREEN_FEASIBLE or c.sim_status != STATUS_SIM_PASSED
            for c in report.candidates):
        raise ValueError(f"invalid nominal candidates for {ident}: {report}")
    before = report.to_canonical_json()
    refs, params, certs, rows = [], {}, [], []
    conditions = {k: RatInterval(Q(x["lower"]), Q(x["upper"])) for k, x in domain.items()
                  if k in OPERATING_CONDITION_PARAMS[report.family]}
    delta = discrepancy(q, obs["unit"], Q(src["model_delta"]))
    for label, graph, intervals in options:
        ref = export_mechanism_ref(graph, screen_report=screen_mechanism(graph))
        rid = ref["mechanism_ref_id"]
        refs.append(ref)
        params[rid] = export_parameter_intervals(graph, intervals)
        row = dict(hypothesis=label, mechanism_ref_id=rid, exclusion_scope=exclusion_scope(label, q))
        rows.append(row)
        try:
            _check_protocol(graph, intervals, conditions, src)
            pred = predict_interval(graph, param_intervals=intervals, operating_conditions=conditions,
                                    discrepancy=delta, observable=q)
        except ArithmeticError as exc:
            row.update(verdict="inconclusive", reason=str(exc))
            continue
        cert = export_model_discrepancy_cert(ref, params[rid], [obs], pred, cert_id=ident+"__"+label,
                                             operating_domain=domain, discrepancy=delta,
                                             protocol_conditions=protocol_conditions(src))
        write(output / "results/discrepancy_certs" / (cert["cert_id"] + ".json"), cert)
        certs.append(cert)
        row.update(cert_id=cert["cert_id"], model_interval=[str(pred.model_lower), str(pred.model_upper)])
    result = dict(schema="discrimination_result@1", criterion="set_disjointness", condition_domain=domain,
                  witness_conditions=domain, candidate_ref_ids=list(params),
                  falsified_ref_ids=[c["mechanism_ref_id"] for c in certs
                                     if c["empirical_verdict"] == "falsified_hard_bound"])
    overlay = apply_falsification_feedback(report, discrimination_result=result, observations=[obs],
                                            discrepancy_certs=certs, mechanism_refs=refs,
                                            parameter_intervals_by_ref=params)
    if not overlay.certificates_untouched or before != report.to_canonical_json():
        raise RuntimeError("discovery report changed during feedback")
    statuses = {c.mechanism_ref_id: c.status for c in overlay.candidate_statuses}
    for row in rows:
        status = statuses[row["mechanism_ref_id"]]
        if status != "not_evaluated":
            row["verdict"] = status
    inputs = dict(mechanism_refs=refs, parameter_intervals_by_ref=params, discrimination_result=result,
                  assumed_kinetics={g.canonical_sha256(): json.loads(g.kinetic_spec.to_canonical_json())
                                    for g in graphs})
    write(output / "results/inputs" / (ident + ".json"), inputs)
    context = {key: src[key] for key in ("proxy_source", "primary_data_doi", "unspecified_conditions",
                                         "underpotential_premise") if key in src}
    if "assumed_charge_min_C" in src["protocol"]:
        context["assumed_charge_min_C"] = src["protocol"]["assumed_charge_min_C"]
    if src["source_group"] == "ye2020":
        context["assumed_partial_pressures_Pa"] = {k: v for k, v in YE_FEED.items() if k.startswith("p_")}
        context["calibration"] = "Same-morphology beta fitted at the assumed feed. Only gamma held out."
    return dict(**context, observation_id=ident, quantity=q, bound_interpretation=obs["bound_interpretation"],
                verdict=rows[0]["verdict"], comparisons=rows, certificates_untouched=overlay.certificates_untouched)


def _band(iv):
    bounds = outward_round(RatInterval(iv.lower, iv.upper), 10**16)
    return [str(bounds.lower), str(bounds.upper)]


def high_pressure_trend(src):
    """Compare reaction quotients at fixed T. No equilibrium constant or outlet fit."""
    rows = []
    for atm in src["pressure_atm"]:
        for ammonia in (Q(1, 20), Q(1, 10)):
            p = [atm*Q("1.01325")*y for y in ((1-ammonia)/4, 3*(1-ammonia)/4, ammonia)]
            gas = peng_robinson(p, T=src["typical_K"])
            if gas.status != UNIQUE:
                raise ArithmeticError(gas.status)
            fn, fh, fa = [x*phi for x, phi in zip(p, gas.phi)]
            quotient = fa**2/(fn*fh**3)
            ideal = p[2]**2/(p[0]*p[1]**3)
            rows.append(dict(pressure_atm=atm, assumed_y_NH3=str(ammonia), phi=list(map(_band, gas.phi)),
                             Z=_band(gas.Z), ideal_Q=str(ideal), fugacity_Q=_band(quotient)))
    def less(left, right):
        return Q(left["fugacity_Q"][1]) < Q(right["fugacity_Q"][0])
    return dict(source=TREND, data_sha256=lab_canonical_sha256(src), scope="qualitative_only",
                T_K=src["typical_K"], assumed_H2_N2=3, rows=rows,
                product_raises_reverse_driving_term=all(less(a, b) for a, b in zip(rows[::2], rows[1::2])),
                pressure_reduces_Q=all(less(b, a) for a, b in zip(rows, rows[2:])),
                nonideal_at_300atm=all(not Q(r["fugacity_Q"][0]) <= Q(r["ideal_Q"]) <= Q(r["fugacity_Q"][1])
                                        for r in rows if r["pressure_atm"] == 300))


def design(output, name, graphs, grid, quantity, unit, intervals=(), delta=0):
    units = dict(p_N2="Pa", p_H2="Pa", p_NH3="Pa", T_temp="K", n15_feed="1", exchange_time="s")
    domain = {k: (min(th.iv(row[k]).lower for row in grid), max(th.iv(row[k]).upper for row in grid),
                  units[k]) for k in grid[0]}
    keys = [g.canonical_sha256() for g in graphs]
    bundle = export_competing_ensemble(
        graphs, condition_domain=domain, condition_grid=grid, observable=quantity,
        param_intervals_by_graph=dict.fromkeys(keys, intervals),
        discrepancy_by_graph=dict.fromkeys(keys, discrepancy(quantity, unit, delta)),
        output_dir=output / "oed" / name)
    ensemble = bundle["ensemble"]
    gaps = [Q(r["min_nonzero_separation"]) for r in ensemble["separations"]]
    best = ensemble["recommended_grid_index"]
    return dict(path=name, observable=quantity, unit=unit, delta=str(delta),
                task_sha256=lab_canonical_sha256(bundle["discrimination_task"]),
                ensemble_sha256=lab_canonical_sha256(ensemble),
                degenerate_separation=ensemble["degenerate_separation"],
                best_indices=[i for i, gap in enumerate(gaps) if gap == gaps[best]],
                recommendation=ensemble["recommended_witness_condition"],
                separation=str(gaps[best]), grid_separations=list(map(str, gaps)))


def _ru_design(output):
    params = dict(K_H=Q(1, 4), a_HH=4, p_NH3=0, p_N2=250000, p_H2=10000, T_temp=673)
    ru = tuple(th.build_nh3_thermal(k, weak_nitrogen=True, **params) for k in (th.PURE, th.ASSISTED))
    scan = [dict(T_temp=673, p_N2=250000, p_H2=p, p_NH3=0) for p in (10000, 20000, 50000, 100000)]
    delta = Q(1, 20)
    result = design(output, RU, ru, scan, "beta_H2", "1",
                    (box("a_TS", 0, 4, "Repulsive transition-state interaction"),), delta)

    def separation(point, lower):
        bands = [predict_interval(g, operating_conditions=point, observable="beta_H2",
                                  param_intervals=(box("a_TS", lower, 4, "Interaction sensitivity"),),
                                  discrepancy=discrepancy("beta_H2", "1", delta)) for g in ru]
        a, b = [RatInterval(x.total_lower, x.total_upper) for x in bands]
        return str(a.separation(b))

    def ceiling(point):
        h = Q(point["p_H2"], 100000)
        n = Q(point["p_N2"], 100000)
        p_eq = sqrt_interval(th.equilibrium_kp(point["T_temp"])*n*h**3)
        return dict(p_NH3_eq_Pa=_band(100000*p_eq), ppm_eq=_band(10**6*p_eq/(h+n+p_eq)))

    edge = dict(scan[0], p_H2=5000)
    full = []
    for A in (Q("0.0000075"), Q("0.015")):
        graph = th.NH3_PureDissociative(**params, a_TS=0, A=A, weak_nitrogen=False)
        obs = th.evaluate_thermal(graph).observables
        full.append(dict(A_s_inv=str(A), a_TS=0, theta_N=_band(obs["theta_N"]),
                         theta_H=_band(obs["theta_H"]), beta_H2=_band(obs["beta_H2"])))
    result.update(
        **ceiling(scan[0]),
        limiting_candidate=dict(**edge, **ceiling(edge), separation=separation(edge, 0),
                                requirements=["ppb-CRDS", "<1 ppb NH3 after feed purification"]),
        attractive_sensitivity=dict(a_TS=[-1, 4], grid_separations=[separation(p, -1) for p in scan],
                                    separation=separation(scan[0], -1)),
        full_nitrogen_balance=dict(p_H2_Pa=10000, pure_dissociation=full),
        scope="Weak-N cleavage-limited laws only. Full N balance can give positive beta for pure "
              "dissociation. Constrain theta_N and theta_H independently.")
    return result


def _mvk_design(output):
    pair = calibrated_pair()
    hydrogen = (250000, MVK_ANCHOR["p_H2"], 400000)
    ammonia = (300, MVK_ANCHOR["p_NH3"], 1200)
    grid = [dict(MVK_ANCHOR, p_H2=h, p_NH3=a) for h in hydrogen for a in ammonia]
    baseline = design(output, MVK + "/beta_baseline", pair, grid, "beta_H2", "1",
                      (box("K_V", Q("0.0001"), Q("0.01"), "Uncalibrated vacancy equilibrium"),),
                      Q("0.15"))
    delta = Q("0.05")
    gamma = design(output, MVK, pair, grid, "gamma_NH3", "1", delta=delta)
    # Certify the continuous rectangle as well as the sampled points.
    domain = dict(MVK_ANCHOR, p_H2=RatInterval(min(hydrogen), max(hydrogen)),
                  p_NH3=RatInterval(min(ammonia), max(ammonia)))
    maximum = th.evaluate_thermal(pair[0], domain).observables["beta_eq"].upper
    if maximum >= Q("0.10"):
        raise ArithmeticError("design approaches equilibrium")
    orders = []
    for point in grid:
        a, b = [th.evaluate_thermal(g, point).observables for g in pair]
        orders.append(dict(p_H2_Pa=point["p_H2"], p_NH3_Pa=point["p_NH3"],
                           Q_over_Kp=_band(a["beta_eq"]), beta_H2=[_band(x["beta_H2"]) for x in (a, b)],
                           gamma_NH3=[_band(x["gamma_NH3"]) for x in (a, b)],
                           gamma_gap=_band(b["gamma_NH3"]-a["gamma_NH3"])))
        if point == MVK_ANCHOR:
            # Both branches share the same thermodynamic correction. Compare
            # corresponding endpoints to cancel it without widening the gap.
            gap = VACANCY_ORDER*(b["phi_V"]-a["phi_V"])
            if a["beta_H2"] != b["beta_H2"] or gap.width or gap.lower != Q(1, 3):
                raise ArithmeticError("unmatched vacancy branches")
    center = grid.index(MVK_ANCHOR)
    gaps = list(map(Q, gamma["grid_separations"]))
    z = Q("1.96")
    gamma.update(
        grid_orders=orders, max_Q_over_Kp=str(maximum), matched_grid_index=center,
        matched_gamma_gap=str(gap.lower), matched_separation=str(gaps[center]),
        min_grid_separation=str(min(gaps)), vacancy_order=VACANCY_ORDER,
        K_V=[str(g.kinetic_spec.K_V) for g in pair],
        statistical_budget=dict(
            model_set_half_width=str(delta), matched_half_gap_before_allowances=str(gap.lower/2),
            normal_two_sided_95_z=str(z), sigma_gamma_strict_upper=str(gaps[center]/(2*z)),
            all_grid_sigma_gamma_strict_upper=str(min(gaps)/(2*z)),
            criterion="Separate two pointwise 95% normal intervals after both model allowances. "
                      "sigma_gamma is the standard error of a local fitted order. No simultaneous coverage claim."),
        protocol=["Vary H2 and NH3 independently. Fit local log-rate slopes at fixed N2 and T.",
                  "Use 15NH3 feed calibration and SSITKA to resolve small net production over inlet NH3.",
                  "Maintain dry feed and lines to prevent LaN hydrolysis."],
        matched_gap_assumptions=[
            "One common vacancy order nu.",
            "Fast vacancy equilibrium proportional to f_H2^(3/2)/f_NH3 in vacancy odds.",
            "Forward irreversible law or the same multiplicative 1-Q/Kp at the matched state.",
            "One refill path per model without parallel channels.",
            "Distal refill uses bare sqrt(H2 activity) in an ideal feed.",
            "Identical differentiable inhibition psi for both paths."])
    return baseline, gamma


def _nier_design(output):
    # Design assumptions. Hunter reports integrated exchange, not a rate
    # constant. Kitano's activation energy is for a different material.
    params = dict(A=4200, Ea=58000, vacancy_order=VACANCY_ORDER, phi_V0=Q("0.105"),
                  eta_esc=Q("0.85"), T_temp=Q("673.15"), p_N2=100000, p_H2=0, p_NH3=0,
                  n15_feed=Q(1, 2), exchange_time=600)
    transient = tuple(th.NH3_MvK_PreReduced_Transient(branch=b, **params)
                      for b in ("direct_split", "distal_m1"))
    nominal = (0, 100, 1000, 10000)
    residual = 10
    pulse = [dict(T_temp=params["T_temp"], p_N2=params["p_N2"], p_H2=RatInterval(p, p+residual),
                  n15_feed=params["n15_feed"], exchange_time=params["exchange_time"]) for p in nominal]
    pinned = (box("phi_V0", Q("0.10"), Q("0.11"), "Assumed controlled vacancy fraction"),
              box("eta_esc", Q("0.8"), Q("0.9"), "Assumed recombination and escape fraction"))
    nier = design(output, NIER, transient, pulse, "nier_zero_h2_rate", "s^-1", pinned)
    nier.update(nominal_p_H2_Pa=nominal, residual_H2_Pa=[0, residual], exchange_time_s=params["exchange_time"],
                Ea_J_mol=params["Ea"], A_s_inv=params["A"], vacancy_order=VACANCY_ORDER,
                calibration="Design scenario only. Kitano 2015 Tables 1-2 (10.1038/ncomms7731) supplies "
                            "58 kJ/mol on Ru electride. Hunter 2013 Table 1 (10.1021/cs400336z) reports "
                            "6-28% integrated lattice exchange in 2400 s on Co3Mo3N, including possible "
                            "net uptake. A and nuisance ranges are assumptions, not fitted Ni/LaN data.",
                controls=["High-resolution MS R > 7200 for 14N15N vs 13C16O.",
                          "Monitor m/z 28/29/30 together to distinguish gas scrambling from lattice exchange.",
                          "Quantify residual H2 with H2/D2 controls. Verify the pinned vacancy fraction over 600 s."],
                branch_order=["direct_split", "distal_m1"])
    for quantity, key in (("lattice_n15_fraction", "lattice_n15_fraction"),
                          ("nier_zero_h2_rate", "exchange_rate_s_inv")):
        bands = []
        for point in pulse:
            predictions = [predict_interval(g, param_intervals=pinned, operating_conditions=point,
                                            observable=quantity) for g in transient]
            bands.append([[str(pred.model_lower), str(pred.model_upper)] for pred in predictions])
        nier[key] = bands
    return nier


def experiment_designs(output):
    ru = _ru_design(output)
    baseline, gamma = _mvk_design(output)
    return dict(ru=ru, beta_baseline=baseline, gamma_high_precision=gamma, transient_nier=_nier_design(output))


def tier_b(output):
    ident = DU + "__bulk_loss_8_percent"
    cert = read(output / "results/discrepancy_certs" / (ident + ".json"))
    obs = read(output / "observations" / (DU + ".json"))
    model = RatInterval(Q(cert["envelope_L"]), Q(cert["envelope_H"]))
    data = RatInterval(Q(obs["value_lower"]), Q(obs["value_upper"]))
    filename = ident + "_disjoint_witness.lean"
    witness = verify_disjointness_lean_witness(model, data, output / "results" / filename)
    write(output / "results/tier_b.json", dict(witness, source=filename, cert_id=ident,
                                               input_digests=cert["input_digests"]))


def run(output=HERE, *, witness=True):
    output = Path(output)
    rows = []
    for path in sorted((HERE / "sources").glob("obs_*.excerpt.json")):
        ident = path.name.removesuffix(".excerpt.json")
        src = read(path)
        obs = observation(ident, src)
        write(output / "observations" / (ident + ".json"), obs)
        rows.append(score_observation(output, obs, src))
    totals = Counter(r["verdict"] for r in rows)
    matrix = Counter(c["verdict"] for r in rows for c in r["comparisons"])
    scopes = Counter(c["exclusion_scope"] for r in rows for c in r["comparisons"])
    card = dict(observations=rows, counts={v: totals[v] for v in VERDICTS},
                comparison_counts={v: matrix[v] for v in VERDICTS},
                exclusion_scope_counts={s: scopes[s] for s in SCOPES},
                scope_basis="All comparisons including controls. Scope describes what a disjoint interval could exclude.",
                aggregation="First hypothesis per observation. Comparison counts include controls.",
                certificates_untouched=all(r["certificates_untouched"] for r in rows),
                checker_backend="python_interval", proof_status="not_run",
                family_extension=dict(producer="FormalChemGen@0.4.1", families=["nh3_thermal", "nh3_electro"],
                                      downstream_enum_update_required=True))
    write(output / "results/falsification_scorecard.json", card)
    trend = high_pressure_trend(read(HERE / "sources" / (TREND + ".excerpt.json")))
    write(output / "results/high_pressure_trend_check.json", trend)
    designs = experiment_designs(output)
    write(output / "oed/index.json", designs)
    if witness:
        tier_b(output)
    return card, trend, designs


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=HERE)
    parser.add_argument("--no-witness", action="store_true")
    args = parser.parse_args()
    card, trend, designs = run(args.output_dir, witness=not args.no_witness)
    print(json.dumps(card["counts"], sort_keys=True))
    for key, result in designs.items():
        print(key, result["recommendation"], "separation", result["separation"])
