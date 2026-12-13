"""Replay Phase 2, including negative controls and optional Lean kernel checks."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from fractions import Fraction as Q
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

import numpy as np

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples.nh3_deep import run_nh3_deep as demo
from formalchemgen import cert_nh3_kernel as kernel, joint_falsification as joint
from formalchemgen import nh3_deep_models as deep, oed_v3 as oed, validate_lab_contract
from formalchemgen.krawczyk_interval import Budget, I, iv
from formalchemgen.sequential_oed import _run, simulate_all


def rejects(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except ValueError:
        return
    raise AssertionError(f"{fn.__name__} accepted invalid input")


def evidence(root):
    docs = demo.load_observations(root)
    # Audit §6. A single reported point does not imply zero measurement error.
    expected = {
        "simpson1984_nitrogenase_h2_flux": ("h2_electron_flux_fraction", ".225", ".321"),
        "yang2023_nitrogenase_atp_per_e": ("atp_per_electron", "2", "2"),
        "lukoyanov2016_reoa_delta_g": ("re_oa_delta_g", "-16.8", "0"),
        "lukoyanov2016_d2_to_2hd": ("hd_per_d2_stoichiometry", "2", "2"),
        "wang2017_felih_ea_and_orders": ("beta_H2", ".88", ".88"),
        "gao2018_nibah2_looping_onset": ("looping_onset_T", "373.15", "373.15"),
        "bonati2023_fe111_barrier_shift": ("delta_barrier_high_vs_low_T", ".18", ".22"),
        "hunter2013_co6mo6n_renitridation": ("refill_661", ".40", ".40"),
        "steinberg2023_cryoem_sei_thickness": ("with_ethanol_Ar", "40e-9", "60e-9"),
        "westhead2025_sei_lif_ratio": ("0mM_EtOH", ".50", ".62"),
        "waluyo2013_ru0001_nh_nd_delta_ea": ("delta_Ea_D_minus_H", "9.66", "20.14"),
        "lukoyanov2016_multiT_tunneling_kie": ("thermal_oa_kie_193K", "5.4", "5.4"),
    }
    assert set(docs) == {"obs_"+key for key in expected}
    for key, (quantity, lo, hi) in expected.items():
        doc = docs["obs_"+key]
        assert doc["provenance"] == ("in_silico_mlip_md" if key.startswith("bonati")
                                     else "lab_measured_literature")
        for c in doc["components"].values():
            validate_lab_contract(c["record"])
            assert c["evidence_tier"] in (1, 2)
        rec = doc["components"][quantity]["record"]
        assert (Q(rec["value_lower"]), Q(rec["value_upper"])) == (Q(lo), Q(hi))
    for path in (next((root/"sources").glob("*.json")), next((root/"observations").glob("*.json"))):
        original = path.read_bytes()
        data = json.loads(original)
        for tag in ("in_silico_simulation", "unknown", None):
            demo.write(path, data | dict(provenance=tag))
            rejects(demo.load_observations, root)
        path.write_bytes(original)
    altered = deepcopy(docs)
    next(iter(altered.values()))["provenance"] = "in_silico_simulation"
    rejects(joint.scorecard, altered, demo.LEGACY)
    return docs


def physics():
    lt = deep.evaluate_nitrogenase_lt()
    assert lt["h2_electron_flux_fraction"] == iv(Q(1, 4)) and lt["fe_bio"] == iv(Q(3, 4))
    assert lt["atp_per_n2"] == iv(16) and lt["hd_per_d2_stoichiometry"] == iv(2)
    assert deep.evaluate_nitrogenase_lt(f=1)["atp_per_n2"] == iv(20)
    assert deep.evaluate_nitrogenase_lt(uncoupled=True)["electrons_per_n2"] == iv(6)
    work = deep.evaluate_nitrogenase_lt(W=50, abs_delta_g_atp=50, work_unit="kJ/mol",
                                        delta_g_bare=45, delta_g_re=-10, delta_g_bind=8)
    assert work["redox_shift"] == iv(Q(50000, 96485)) and work["driven_delta_g"] == iv(-5)
    assert work["re_oa_delta_g"] == iv(-2) and work["re_oa_rescue"] == iv(1)
    d = deep.evaluate_dynamic_sei_and_non_che(
        L0=3, D=2, t=4, eta=Q(1, 4), h=Q(1, 10), Q_N=100, Q_tot=125, Q_rec=90,
        a1=2, a2=1, mu1=1, mu2=4, alpha1=2, alpha2=5, c1=3, c2=6, theta=1,
        delta_g_convert=-2, delta_g_regenerate=1)
    assert d["sei_thickness"] == iv(5) and d["proton_supply"] == iv(Q(1, 6))
    assert d["cumulative_fe"] == d["cumulative_fe_bound"] == iv(Q(18, 25))
    assert [d[k] for k in ("mu_eff", "alpha_eff", "c_eff")] == list(map(iv, (3, 4, 5)))
    assert d["delta_phi_second_derivative"].upper < 0 and d["apparent_ea"] == d["ea_lower_bound"]
    assert d["looping_exergonic"] == iv(1) and d["imide_amide_stage_sum"] == iv(-3)
    assert d["imide_amide_exergonic"] == iv(0)
    for k in ("imide", "imide_amide"):
        assert [d[f"{k}_net_{s}"] for s in ("N2", "H2", "NH3")] == list(map(iv, (-1, -3, 2)))
    rejects(deep.evaluate_dynamic_sei_and_non_che, lambda_=0)
    for mu, alpha, gain in ((0, 0, 0), (-1, 0, 1), (1, -2, Q(1, 4)), (0, 2, 1)):
        optimum = deep.bounded_field_optimum(delta_mu_net=mu, delta_alpha_net=alpha, E_max=1)
        assert optimum["max_field_reduction"] == iv(gain)
        assert optimum["field_breakthrough"] == iv(int(mu != 0 or alpha > 0))
    ens = deep.evaluate_subsurface_and_ensemble(
        C_s=3, r=2, J=1, k_in=2, scale=4, weight_derivatives=(Q("-0.2"), Q("-0.2")))
    assert ens["initial_slope"] == ens["baseline_initial_slope"] == ens["x_s_limit"] == iv(Q(2, 3))
    assert ens["x_s"].upper < ens["x_0"].lower and ens["equilibrium_bulk_odds"] == iv(2)
    assert ens["theta_b_equilibrium"] == ens["scaled_theta_b_equilibrium"] == iv(Q(2, 3))
    assert ens["variance"].lower > 0 and ens["bonati_shift"] == iv(Q(1, 5))
    assert deep.evaluate_subsurface_and_ensemble(barriers=(1, 1))["variance"] == iv(0)
    kie = deep.evaluate_multimode_kie(modes=(1, -2), anharmonic_shift=2,
                                    betas=(Q(1, 4), Q(1, 2), 1))
    assert kie["Q_W"] == iv(Q(22, 21)) and kie["log_kie_semiclassical"] == iv(1)
    assert kie["wigner_secant_gap"].lower > 0 and kie["semi_secant_gap"] == iv(0)
    fit = deep.single_temperature_kie_fit(beta=1, r0=Q(3, 2), rho=Q(1, 4))
    for branch in ("pure", "assisted"):
        assert fit[branch+"_rate_H"].contains(Q(3, 2)) and fit[branch+"_kie"].contains(Q(1, 4))
    inversion = deep.invert_two_temperature_kie(beta1=1, beta2=3, y1=-1, y2=5)
    assert inversion == dict(ln_A=iv(-4), delta_E_zpe=iv(3))
    rejects(deep.three_temperature_secants, betas=(1, 2, 3), c_H=1, c_D=Q(1, 2))
    rejects(deep.three_temperature_secants, betas=(1, 1, 2), c_H=1, c_D=Q(1, 2))


def joint_results(card, docs):
    assert card["schema"] == "joint_falsification_scorecard@1"
    assert card["max_param_boxes"] == 2048
    assert (card["inner_budget"]["max_leaves"], card["inner_budget"]["max_bits"]) == (512, 4096)
    mvk = {f"MvK_m{m}_nu{nu}" for m in (0, 1) for nu in (1, 2)}
    expected = {f"ye2020_nilan_{s}_joint": (mvk, {"weak_N_pure", "full_N_pure", "H_assisted"})
                for s in ("bulk", "np", "cross_morphology")}
    expected.update(kitano2015_ru_c12a7_joint=({"electride_H_transfer"}, {"weak_N_pure", "H_assisted"}),
                    nitrogenase_femoco_joint=({"LT_E4_re_oa"}, {"uncoupled_6e"}),
                    waluyo2013_ru0001_multiT_kie_joint=({"classical_ZPE_only", "Wigner"}, set()),
                    linrr_sei_joint=({"stratified_electron_ledger"}, {"Du_high_loss"}))
    groups = card["groups"]
    assert groups.keys() == expected.keys()
    hd = groups["nitrogenase_femoco_joint"]["constraints"][2]
    assert hd["observable"] == "hd_per_d2_stoichiometry" and hd["bound_kind"] == "mechanistic_constraint"
    for name, _, _, targets, models in joint.problems(docs, demo.LEGACY):
        group = groups[name]
        shared = "cross_morphology" in name or name.startswith(("linrr", "nitrogenase"))
        assert group["exclusion_scope"] == (joint.SHARED if shared else joint.RESTRICTED)
        assert group["constraints"] == [t.record() for t in targets]
        assert group["evidence_tier"] == max(t.tier for t in targets)
        accepted, excluded = expected[name]
        assert {m.name for m in models} == accepted | excluded
        for m, row in zip(models, group["results"], strict=True):
            assert m.name == row["model"] and row["root_box"] == joint.encode(m.box)
            if m.name in accepted:
                assert row["verdict"] == joint.WITNESS and "cert_tree" not in row
                assert joint.verify_witness(m, targets, row["witness"])
            else:
                assert row["verdict"] == joint.EXCLUDED and "witness" not in row
                assert joint.verify_tree(m, targets, row["cert_tree"])


def fail_closed(card, docs):
    name, _, _, ts, models = next(joint.problems(docs, demo.LEGACY))
    # Same material and condition. A single-observable search can fit each
    # order separately, but no common K_V fits both at this fixed inhibition.
    control = kernel.fixed_inhibition_control(models)
    for target in ts:
        row = joint.solve_joint(control, [target])
        assert joint.verify_witness(control, [target], row["witness"])
    cover = joint.solve_joint(control, ts)
    assert cover["verdict"] == joint.EXCLUDED and joint.verify_tree(control, ts, cover["cert_tree"])
    partial = joint.solve_joint(control, ts, max_param_boxes=cover["parameter_evaluations"]-1)
    assert partial["verdict"] == joint.UNKNOWN and "cert_tree" not in partial
    m = models[0]
    tree = card["groups"][name]["results"][0]["cert_tree"]
    assert not joint.verify_tree(m, ts, tree | {"cut": "5"})
    assert not joint.verify_tree(m, ts, tree | {"right": None})
    bad = deepcopy(card)
    bad_tree = bad["groups"][name]["results"][0]["cert_tree"]
    bad_tree["left"]["enclosure"][1] = str(ts[0].lower)
    assert not joint.verify_tree(m, ts, bad_tree)
    rejects(kernel.export_certs, bad, docs, demo.LEGACY)
    assert not ts[0].excludes(iv(ts[0].lower))
    for opts in (dict(max_param_boxes=0), dict(max_param_boxes=3),
                 dict(budget=Budget(max_leaves=0)), dict(budget=Budget(max_bits=3))):
        row = joint.solve_joint(m, ts, **opts)
        assert row["verdict"] == joint.UNKNOWN and "cert_tree" not in row
    inputs = kernel.contraction_inputs()
    assert kernel.verify_contraction(inputs)
    for bad in (inputs | {"q": 1}, inputs | {"D": (0, 1)}, inputs | {"F_m": (0, 0)},
                {k: v for k, v in inputs.items() if k != "J"}):
        assert not kernel.verify_contraction(bad)
        rejects(kernel._electride, bad)


def designs(p):
    ru, mvk, exchange, li = (p[k] for k in ("oed1", "oed2", "oed3", "li_sei_alloy"))
    points = ru["points"]
    assert [r["p_H2_Pa"] for r in points] == [5000, 8000, 12500, 20000]
    assert ru["p_total_Pa"] == 280000 and min(r["p_Ar_plus_tracer_Pa"] for r in points) == 10000
    assert math.isclose(ru["estimator"]["Sxx"], 1.0604921, abs_tol=2e-8)
    cases = ru["error_budget"]["cases"]
    assert [c["a_TS"] for c in cases.values()] == [[0, 4], [-1, 4]]
    assert [round(c["normal_approx_relative_rate_se_max"], 4) for c in cases.values()] == [.0317, .0232]
    assert [round(c["relative_rate_se_max"], 4) for c in cases.values()] == [.0239, .0175]
    ratio = np.array([.02, .01, .005, .002])
    forward = np.sqrt([r["p_H2_Pa"] for r in points])
    rates = np.repeat((forward*(1-ratio))[:, None], 3, axis=1)
    assert math.isclose(oed.estimate_ru(rates, ratio, [0.0095]*4, [.19]*4)["beta_H2"], .5)
    rejects(oed.estimate_ru, rates, ratio, [0]*4, [.191]*4)
    rejects(oed.estimate_ru, rates, ratio, [.01]*4, [0]*4)
    for point_se, separated in ((.0232, False), (.0175, True)):
        sample = rates*np.exp(np.array([-1., 0., 1.])*point_se*math.sqrt(3))
        fit = oed.estimate_ru(sample, ratio, [0]*4, [.19]*4)
        assert math.isclose(fit["df"], ru["error_budget"]["equal_point_se_df"])
        width = fit["ci95"][1]-fit["ci95"][0]
        assert (width < cases["attractive"]["gap_after_allowances"]) == separated
    curve = mvk["matched_trajectory"]
    assert [round(r["p_NH3_Pa"], 2) for r in curve] == [442.53, 600., 895.63]
    for r in curve:
        assert math.isclose(r["Q_over_Kp"], .006975, abs_tol=5e-7)
        assert math.isclose(r["vacancy_odds_per_K_V"], curve[0]["vacancy_odds_per_K_V"])
    assert len(mvk["grid"]) == 9 and round(mvk["max_Q_over_Kp"], 4) == .0471
    assert mvk["estimator"]["branch_gap"] == .5
    assert [mvk["reagents"][k]["catalog"] for k in ("depleted_14NH3", "enriched_15N2")] == ["608777", "917540"]
    idx = [1, 0, 2, 1, 2, 0]
    times = np.arange(len(idx))
    rates = np.sqrt([curve[i]["p_H2_Pa"] for i in idx])*np.exp(.01*times)
    fit = oed.estimate_mvk(idx, times, rates, np.eye(len(idx))*1e-5)
    assert math.isclose(fit["I_MvK"], .5) and math.isclose(fit["log_rate_drift_per_time"], .01)
    assert round(mvk["error_budget"]["protocol_relative_rate_se_max"], 5) == .03391
    noisy = oed.estimate_mvk(idx, times, rates, np.eye(len(idx))*2*.042**2)
    assert not noisy["disjoint_precision"] and not noisy["protocol_precision"]
    flows = np.zeros((3, 5))
    flows[:, 3] = -.1
    controls = dict(plateau_start=1, steady_tolerance=0, max_condition=10)
    for j in (np.ones((5, 1)), np.eye(5)[:, :2]):
        rejects(oed.isotope_balance, [0, 1, 2], flows, j, **controls)
    for j in (np.eye(5), np.diag([1, 1, 1, 1, 1e-9]), np.tile(np.eye(5), (3, 1))):
        balance = oed.isotope_balance([0, 1, 2], flows, j, **controls)
        assert balance["identifiable"] and math.isclose(balance["condition_number"], 1)
        assert math.isclose(balance["net_NH3_rate"], .1)
    for j in (np.zeros((5, 5)), np.ones((5, 5)), np.ones((5, 5))+.001*np.eye(5)):
        balance = oed.isotope_balance([0, 1, 2], flows, j, **controls)
        assert not balance["identifiable"] and balance["net_NH3_rate"] is None
    assert exchange["model"]["f0_range"] == [.00337, .00422]
    L, G, J, f0, fg0 = 40, 75, .24, .00366, .998
    fs, fg = oed.finite_inventory(100, L, G, J, f0, fg0)
    assert math.isclose(L*fs+2*G*fg, L*f0+2*G*fg0)
    assert math.isclose(fg-fs, (fg0-f0)*math.exp(-100*J*(1/L+1/(2*G))))
    inv = oed.estimate_exchange(100, L, G, f0, fg0, fs, fg, np.zeros((6, 6)))
    assert math.isclose(inv["J_atoms_per_time"], J)
    controls = dict(residual_HD_max=.01, matched_vacancies=True, positive_control=True)
    assert oed.exchange_comparison([.46]*2, [1]*2, residual_HD_upper=0, **controls)["comparison"] == "meets_bound"
    assert oed.exchange_comparison([.46]*2, [1]*2, residual_HD_upper=.02, **controls)["premise"] == "unmet"
    high, alloy = li["high_fe_sei"], li["planar_alloy"]
    assert high["FE_target"][0] == .94 and math.isclose(high["eta_crit"], 3/47)
    assert round(high["sigma_eta_pp_max"], 3) == .137 and high["power"] == .8
    assert alloy["example_FE_lower"] == .84 and round(alloy["example_eta_crit"], 4) == .1905
    assert li["operando_7Li_NMR"]["cumulative_flux_bound_from_null"] is None
    assert math.isclose(oed.eta_critical(.94, .01), 5/94)
    ledger = li["ledger"]
    charge = 3*ledger["F_C_mol"]*1e-6
    assays = dict.fromkeys(ledger["input_and_covariance_order"], 0.)
    assays.update(free_NH3_mol=.8e-6, bound_Li3N_mol=.2e-6, SEI_C=.06*charge, Q_total_C=1.06*charge)
    report = oed.electron_ledger(assays, np.zeros((len(assays), len(assays))))
    assert math.isclose(report["eta"]["value"], .06) and abs(report["balance_residual_C"]["value"]) < 1e-12
    pilot = dict(sigma_eta_target=high["sigma_eta_max"], a_li=.1, local_mV=25, Ru_ohm=1.)
    assert oed.planar_duration([0, 1], -.01, 1e-8, 0, 1e-9, .001, **pilot) is None
    assert oed.planar_duration([0, 3], -.01, 1e-8, 0, 1e-9, .001, **pilot)["duration_s"] == 3
    print(f"OED v3 Sxx={ru['estimator']['Sxx']:.10f}  Q/Kp={curve[1]['Q_over_Kp']:.9f}  "
          f"grid_max={mvk['max_Q_over_Kp']:.9f}  delta_I={mvk['estimator']['branch_gap']}  "
          f"sigma_eta={high['sigma_eta_pp_max']:.6f} pp")
    print(f"Triplicate Ru SE limits {cases['repulsive']['relative_rate_se_max']:.4%}, "
          f"{cases['attractive']['relative_rate_se_max']:.4%}  "
          f"MvK independent endpoint limit {mvk['error_budget']['independent_endpoint_se_strict_max']:.4%}")


def trajectories(records):
    assert set(records) == {"oed1", "oed2", "oed3", "multiT_kie"}
    for record in records.values():
        assert record["provenance"] == "in_silico_simulation"
        assert record["noise_model"]["distribution"] == "Gaussian"
        assert record["converged"] and record["stop_reason"] == "precision_reached"
        assert record["trajectory"][-1]["max_precision_ratio"] <= 1
        assert 0 < record["final_uncertainty"] < record["initial_uncertainty"]
        assert any(step["selection"] == "adaptive" for step in record["trajectory"])
    assert len(records["multiT_kie"]["design_points"]) == 5
    # Replay the actual adaptive, uneven replicate counts with the delivered estimators.
    ru = records["oed1"]
    rates = [[] for _ in ru["design_points"]]
    for step in ru["trajectory"]:
        for obs in step["observations"]:
            rates[obs["point_index"]].append(obs["raw_rate"])
    fit = oed.estimate_ru(rates, [p["Q_over_Kp"] for p in ru["design_points"]],
                          [0]*4, [p["theta_H"] for p in ru["design_points"]],
                          log_sigma_floor=ru["noise_model"]["sigma"])
    assert ru["reading_count"] == sum(map(len, rates))
    assert math.isclose(fit["beta_H2"], ru["estimate"]) and math.isclose(fit["sigma_beta"], ru["final_uncertainty"])
    mvk = records["oed2"]
    idx, raw = [], []
    for step in mvk["trajectory"]:
        for obs in step["observations"]:
            idx.extend((1, obs["point_index"], 1))
            raw.extend((obs["center_before"], obs["raw_rate"], obs["center_after"]))
    gls = oed.estimate_mvk(idx, range(len(raw)), raw, np.eye(len(raw))*mvk["noise_model"]["sigma"]**2)
    assert len(raw) == mvk["reading_count"] and gls["protocol_precision"]
    assert math.isclose(gls["I_MvK"], mvk["estimate"]) and math.isclose(gls["sigma_I"], mvk["final_uncertainty"])
    assert all(r["stop_reason"] == "budget_exhausted" for r in simulate_all(max_steps=1).values())
    # Force a plateau without depending on one particular Gaussian noise realization.
    fallback = _run(1, 5, .1, lambda mode, rng: dict(observations=[], uncertainty=1., estimate=0.))
    assert fallback["stop_reason"] == "no_contraction" and not fallback["converged"]
    assert fallback["trajectory"][-1]["selection"] == "balanced_fallback"


def lean_check(root):
    directory = demo.HERE / "joint_results/lean_kernel_certs"
    files = sorted(directory.glob("*.lean"))
    assert {p.stem for p in files} == {"Electride", "YeBulk", "YeFixedInhibition", "Nitrogenase"}
    for p in files:
        s = p.read_text()
        assert s.startswith("import Papers.NH3SynthesisDeepTheory.Statement\n")
        assert not re.search(r"\b(sorry|axiom|admit|native_decide)\b", s)
        if p.stem != "Electride":
            assert ".split " in s and s.count(".leaf ") >= 2 and "decide +kernel" in s
    root = root or os.getenv("FORMALCHEM_ROOT")
    if root is None:
        print("Lean not_run (no FormalChem checkout specified)")
        return
    root = Path(root).expanduser().resolve()
    if not root.is_dir() or not (root / "lean-toolchain").is_file():
        raise ValueError("invalid FormalChem root")
    if not (root / ".lake/build/lib/lean/Papers/NH3SynthesisDeepTheory/Statement.olean").is_file():
        print("Lean not_run (Papers.NH3SynthesisDeepTheory.Statement.olean not built)")
        return
    lake = shutil.which("lake") or Path.home() / ".elan/bin/lake"
    cmd = [lake, "env", "lean"]
    version = subprocess.check_output([*cmd, "--version"], cwd=root, text=True, timeout=60)
    assert re.search(r"version 4\.36\.0[, )]", version), version

    def compile_one(p):
        proc = subprocess.run([*cmd, "-DautoImplicit=false", "-DrelaxedAutoImplicit=false", str(p)],
                              cwd=root, capture_output=True, text=True, timeout=180)
        log = proc.stdout + proc.stderr
        if proc.returncode or "sorryAx" in log:
            raise AssertionError(log)
        expected = {"unique_site_root", "unique_cage_root", "physical_residual", "residual_at_center"} \
            if p.stem == "Electride" else {"excluded"}
        printed = re.findall(r"'NH3Deep\.(\w+)\.(\w+)' depends on axioms:\s*\[([^\]]*)\]", log)
        assert {(ns, thm) for ns, thm, _ in printed} == {(p.stem, k) for k in expected}, log
        for _, _, axioms in printed:
            assert {a.strip() for a in axioms.split(",")} <= {"propext", "Classical.choice", "Quot.sound"}, log
        return len(printed)

    with ThreadPoolExecutor(len(files)) as pool:
        count = sum(pool.map(compile_one, files))
    print(f"Lean 4.36.0 verified {len(files)} files, {count} declarations, standard axioms only")


def main():
    if not __debug__:
        raise RuntimeError("benchmark requires Python assertions")
    parser = argparse.ArgumentParser()
    parser.add_argument("--formalchem-root", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        card, protocols, records = demo.run(root)
        for name in ("sources", "observations", "joint_results", "oed_v3", "in_silico_oed"):
            def snapshot(base):
                return {p.relative_to(base): p.read_bytes() for p in (base/name).rglob("*") if p.is_file()}
            assert snapshot(root) == snapshot(demo.HERE), f"missing or stale {name} artifacts"
        docs = evidence(root)
        print("12 literature records, provenance rejection and replay matched", flush=True)
        physics()
        print("Deep physics and domain checks matched")
        joint_results(card, docs)
        fail_closed(card, docs)
        groups = card["groups"]
        families = {"ye2020" if key.startswith("ye2020_") else key for key in groups}
        count = sum(len(group["results"]) for group in groups.values())
        print(f"{len(families)} joint benchmarks, {len(groups)} groups, {count} verdicts, "
              "cover and contraction negative checks matched")
        designs(protocols)
        trajectories(records)
        print("4/4 synthetic trajectories converged, exhaustion and fallback matched", flush=True)
    lean_check(args.formalchem_root)


if __name__ == "__main__":
    main()
