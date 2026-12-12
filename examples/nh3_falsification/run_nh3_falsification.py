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
from formalchemgen.krawczyk_interval import UNIQUE, peng_robinson
from formalchemgen.schema import OPERATING_CONDITION_PARAMS, STATUS_SCREEN_FEASIBLE, STATUS_SIM_PASSED


TREND = "bench_stoltze1988_fe_300atm_trend"
DU = "obs_du2022_linrr_highfe"
RU = "ru_frumkin_vs_h_assisted"
MVK = "mvk_high_precision_gamma"
NIER = "mvk_prereduced_transient_nier"
VERDICTS = ("falsified_hard_bound", "inconsistent_at_coverage", "consistent", "inconclusive")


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
    return {k: dict(lower=str(int(v)), upper=str(int(v)), unit="1") for k, v in flags.items()}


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
        if charge/Q(protocol["assumed_charge_min_C"]) > Q(1, 1000):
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


def calibrated_pair(beta):
    # Illustrative design coordinates, not measured Ye partial pressures.
    # h=1/2, b_psi=-1/4, g_psi=-9/10. Invert the vacancy equilibrium
    # separately for m=0,1. Both branches share the same metal inhibition.
    graphs = []
    for m, kind in enumerate((th.DIRECT, th.VACANCY)):
        v = 1 - (beta+Q(1, 4)-Q(m, 2))/3
        kv = v/(1-v)*Q(1, 10)/Q(3, 4)**3
        graphs.append(th.build_nh3_thermal(kind, K_H=Q(16, 9), a_HH=0, vacancy_order=2,
                                           K_NH3=90, K_V=kv, p_H2=56250, p_NH3=10000,
                                           p_N2=33750, T_temp=Q("673.15")))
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
        # Including the activation threshold and inactive branch attains
        # both endpoints. No Du potential measurement is inferred here.
        return [
            ("bulk_loss_8_percent", el.NH3_LiSEI_BulkMetal(eta_loss=Q(8, 100), c_SEI=0),
             (box("U", 0, Q(1, 50), "Assumed threshold-straddling potential range", "V"),)),
            ("unthrottled_HER", el.NH3_LiSEI_BulkMetal(eta_loss=0, c_SEI=1, h_coeff=10), ()),
            ("low_loss_alloy", el.NH3_LiSEI_UnderpotentialAlloy(eta_loss=Q(1, 50)), ()),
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
        # Use the sample's beta for calibration even when the evidence spans both morphologies.
        beta_src = read(HERE / "sources" / (key + ".excerpt.json"))
        samples = beta_src.get("raw_value_morphologies", [beta_src["protocol"]["morphology"]])
        orders = dict(zip(samples, beta_src["raw_values"], strict=True))
        beta = Q(orders[protocol["morphology"]])
        direct, distal = calibrated_pair(beta)
        pair = [("matched_direct", direct, ()), ("matched_distal", distal, ())]
        if src["quantity"] == "gamma_NH3":
            return pair
        feed = dict(weak_nitrogen=True, T_temp=Q("673.15"), p_H2=56250, p_NH3=10000, p_N2=33750)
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
        row = dict(hypothesis=label, mechanism_ref_id=rid)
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
    return dict(observation_id=ident, quantity=q, bound_interpretation=obs["bound_interpretation"],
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
    domain = {k: (min(row[k] for row in grid), max(row[k] for row in grid), units[k]) for k in grid[0]}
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


def experiment_designs(output):
    ru = tuple(th.build_nh3_thermal(k, weak_nitrogen=True, K_H=Q(1, 4), a_HH=4, p_NH3=0)
               for k in (th.PURE, th.ASSISTED))
    # Include the lower 0.05 bar design point in §4.3 as well as the
    # requested 0.1–10 bar instrument range. Report both optimizations.
    scan = [dict(T_temp=673, p_N2=250000, p_H2=p) for p in (5000, 10000, 20000, 50000, 150000, 400000, 10**6)]
    ru_result = design(output, RU, ru, scan, "beta_H2", "1",
                       (box("a_TS", 0, 4, "Repulsive transition-state interaction"),), Q(1, 20))
    i = max((i for i, p in enumerate(scan) if p["p_H2"] >= 10000),
            key=lambda i: Q(ru_result["grid_separations"][i]))
    ru_result["within_0_1_to_10_bar"] = dict(p_H2_Pa=scan[i]["p_H2"], separation=ru_result["grid_separations"][i])

    pair = calibrated_pair(Q(6, 5))
    base = [dict(T_temp=Q("673.15"), p_N2=33750, p_H2=p, p_NH3=10000)
            for p in (25000, 56250, 100000)]
    baseline = design(output, MVK + "/beta_baseline", pair, base, "beta_H2", "1",
                      (box("K_V", Q(1, 100), 2, "Uncalibrated vacancy equilibrium"),), Q(15, 100))
    # Preserve f_H2^(3/2)/f_NH3 on the scan. This holds the two vacancy
    # fractions fixed, so the calibrated beta match persists at every point.
    precise = [dict(base[1], p_H2=56250*s**2, p_NH3=10000*s**3)
               for s in (Q(1), Q(1, 2), Q(5, 4))]
    gamma = design(output, MVK, pair, precise, "gamma_NH3", "1", delta=Q(1, 20))
    gamma["target_sigma_strict_upper"] = "1/6"
    gamma["matched_orders"] = []
    for point in precise:
        a, b = [th.evaluate_thermal(g, point).observables for g in pair]
        if a["beta_H2"] != b["beta_H2"] or a["beta_H2"].width:
            raise ArithmeticError("unmatched hydrogen orders")
        diff = b["gamma_NH3"]-a["gamma_NH3"]
        if diff.width:
            raise ArithmeticError("uncertified order difference")
        gamma["matched_orders"].append(dict(beta=str(a["beta_H2"].lower), gamma_gap=str(diff.lower)))

    transient = tuple(th.NH3_MvK_PreReduced_Transient(branch=b, p_NH3=0)
                      for b in ("direct_split", "distal_m1"))
    pulse = [dict(T_temp=Q("673.15"), p_N2=100000, p_H2=p, n15_feed=Q(1, 2), exchange_time=1)
             for p in (0, 1000, 10000)]
    pinned = (box("phi_V0", Q(5, 100), Q(15, 100), "Pinned pre-reduced vacancy fraction"),
              box("eta_esc", Q(1, 10), 1, "Recombination and escape fraction"))
    nier = design(output, NIER, transient, pulse, "nier_zero_h2_rate", "s^-1", pinned)
    nier["lattice_n15_fraction"] = []
    for point in pulse:
        bands = []
        for graph in transient:
            pred = predict_interval(graph, param_intervals=pinned, operating_conditions=point,
                                    observable="lattice_n15_fraction")
            bands.append([str(pred.model_lower), str(pred.model_upper)])
        nier["lattice_n15_fraction"].append(bands)
    return dict(ru=ru_result, beta_baseline=baseline, gamma_high_precision=gamma, transient_nier=nier)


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
    card = dict(observations=rows, counts={v: totals[v] for v in VERDICTS},
                comparison_counts={v: matrix[v] for v in VERDICTS},
                aggregation="First hypothesis per observation. Comparison counts include controls.",
                certificates_untouched=all(r["certificates_untouched"] for r in rows),
                checker_backend="python_interval", proof_status="not_run",
                family_extension=dict(producer="FormalChemGen@0.4.0", families=["nh3_thermal", "nh3_electro"],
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
