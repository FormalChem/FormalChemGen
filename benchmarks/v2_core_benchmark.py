"""Deterministic acceptance checks for the exact v2 pipeline."""
from dataclasses import replace
from fractions import Fraction as F
from pathlib import Path
import json
import subprocess
import sys
import tempfile

from examples.nature2024_li_nrr_v2.run_case import (DELTA, build_model, hypotheses, observations, point, run, summary)
from formalchemgen.cert import verify_certificate
from formalchemgen.constraints import screen_box_linear_relaxation, screen_operating_point
from formalchemgen.intervals import RatInterval as I
from formalchemgen.inversion import InversionBudget, invert_parameters
from formalchemgen.lab_bridge import (export_discrimination_task_v2, export_experiment_observation_v2,
                                      import_experiment_observation_v2, validate_lab_contract)
from formalchemgen.optimize import design_discriminating_experiment, evaluate_robust, optimize_operating_window
from formalchemgen.workflow import run_v2_pipeline
from formalchemgen.model import LinearConstraint, monotone_enclosure


def check_inversion(model):
    interval = I(1, 3)
    exact = monotone_enclosure(lambda p: p["x"] / p["x"], {"x": interval}, {"x": 0})
    assert exact == I(1, 1) and interval / interval == I("1/3", 3)
    training, _ = observations()
    impossible = replace(training[0], measured_interval=I(2, 3))
    empty = invert_parameters(model, [impossible], discrepancy_delta=DELTA)
    assert empty.inner == empty.boundary == () and empty.status == "falsified"
    assert empty.falsified_object == ("model_structure", "discrepancy_delta", "prior_box")
    for budget in (InversionBudget(max_depth=0), InversionBudget(max_bits=1),
                   InversionBudget(max_leaves=1), InversionBudget(max_sec=0)):
        unresolved = invert_parameters(model, training, discrepancy_delta=DELTA, budget=budget)
        assert unresolved.status == "indeterminate" and unresolved.boundary
        assert unresolved.stop_reason == "budget_exhausted"
    prior = {p.name: p.prior for p in model.parameters}
    relaxation = LinearConstraint("weak", (("theta_conv", 1),), 0)
    core = screen_box_linear_relaxation(model, prior, point(), linear_relaxations=[relaxation])
    assert set(core.unsat_core) == {"bounds.theta_conv", "weak"}
    assert screen_operating_point(model, point(p_gas="1.08")).unsat_core == ("gas_over",)
    assert screen_operating_point(model, point(c_H2O=25)).unsat_core == ("water_limit",)
    assert screen_operating_point(model, point(j_on=30)).status == "sat"


def check_cover(model, feasible):
    assert feasible.status == "feasible" and 0 < feasible.inner_volume_ratio <= feasible.outer_volume_ratio < 1
    assert feasible.outer_volume_ratio + feasible.pruned_volume_ratio == 1
    training, _ = observations()
    for obs in training:
        spec = model.observable(obs.observable_name)
        target = obs.measured_interval - DELTA[spec.name]
        for box in feasible.inner:
            assert target.contains(spec.enclose(box, obs.operating_point))
    for conv, her in (("5.15", ".25"), ("3.65", ".14")):
        p = dict(theta_conv=F(conv), theta_her=F(her), theta_w=F(4), theta_V0=F("3.2"))
        for obs in training:
            y = model.observable(obs.observable_name).evaluate_point(p, obs.operating_point)
            assert (obs.measured_interval - DELTA[obs.observable_name]).contains(y)
        assert any(all(box[k].contains(v) for k, v in p.items()) for box in feasible.outer)


def check_report(result):
    report = result["optimization"]
    assert report.dominance_mode == "uncoupled"
    assert "robust_dominance_certified" in result["certificate"].required_theorems
    assert "paired_dominance_certified" not in result["certificate"].required_theorems
    assert not result["holdout"]
    assert result["evidence_stage"] == "literature_only"
    assert result["recommendation_status"] == "blocked_pending_local_validation"
    assert result["recommended_operating_point"] is None and result["diagnostic_candidates"]
    assert 2 <= len(result["next_calibration_experiments"]) <= 3
    audit = result["audit_report"]
    assert ("controlled", "voltage") in audit.shared_batch_groups.values()
    assert any(r.reference_id == "Cu-SSC" and r.duration_s == 1740 and len(r.changed_factors) == 6
               for r in audit.confounded_references)
    baseline, *external = report.external_comparisons
    assert baseline.regime_kind == "same_structure_baseline" and baseline.beats_reference
    assert {r.regime_kind for r in external} == {
        "long_term_steady_state", "cross_structure_ceiling"}
    assert all(r.candidate_interval.upper < r.reference_interval.lower and not r.beats_reference
               for r in external)
    assert result["diagnostics"]["high_FE"]["inconsistent"]
    water = result["feasible_set"].outer_hull["theta_w"]
    assert 0 < water.lower < water.upper < 12
    base = report.baseline_eval
    assert base.model_intervals["V_cell"].upper <= F("4.5") < base.intervals["V_cell"].upper
    assert not base.admissible and "voltage_limit" in base.safety_violations
    assert all(row["operating_point"] != base.operating_point for row in result["next_calibration_experiments"])
    assert report.dominating_candidates and report.kinetic_failure_controls
    for e in report.dominating_candidates:
        u = e.operating_point
        assert e.intervals["FE"] == e.model_intervals["FE"] + DELTA["FE"]
        assert e.objective_interval == e.intervals["FE"] * (u["j_on"] * u["t_on"] / (
            u["t_on"] + u["t_rest"]) * F(10**6, 289455))
        assert e.intervals["EE"] == F("1.17") * e.intervals["FE"] / e.intervals["V_cell"]
        assert e.admissible and e.objective_interval.lower > report.baseline_eval.objective_interval.upper
        assert e.intervals["FE"].lower >= F(1, 2) and e.intervals["V_cell"].upper <= F("4.5")
    assert all(e.admissible and e.intervals["FE"].upper < F(".4") for e in report.kinetic_failure_controls)
    rejected = report.hardware_infeasible_controls
    assert any(e.operating_point["L_gap"] == 4 and e.operating_point["j_on"] == 30
               and "voltage_limit" in e.safety_violations and not e.admissible for e in rejected)
    assert {"gas_over", "water_limit"} <= {k for e in rejected for k in e.unsat_core}
    oed = result["oed"]
    assert oed.discriminating and oed.max_gap == oed.interval_a.gap(oed.interval_b) > 0


def check_paired(model, result):
    # Use an admissible baseline so its self-comparison exercises independent residuals.
    baseline = point(L_gap=2)
    candidate = result["optimization"].dominating_candidates[0].operating_point
    options = dict(baseline_point=baseline, objective_name="r_NH3", failure_observable="FE",
                   failure_threshold=F(2, 5), extra_min_bounds={"FE": F(1, 2)})
    feasible = result["feasible_set"]
    try:
        optimize_operating_window(model, feasible, (), dominance_mode="bogus", **options)
    except ValueError as exc:
        assert str(exc) == "invalid dominance_mode"
    else:
        raise AssertionError("invalid dominance mode accepted")
    report = optimize_operating_window(model, feasible, [baseline, candidate], dominance_mode="paired", **options)
    reference, best = report.evaluations
    assert report.dominance_mode == "paired" and report.dominating_candidates == (best,)
    assert reference.admissible and reference.paired_gain_interval.lower < 0 < reference.paired_gain_interval.upper
    assert best.operating_point != baseline and best.paired_gain_interval.lower > 0
    print("Li-NRR paired gain:", best.paired_gain_interval, flush=True)


def check_certificate(model, result):
    cert = result["certificate"]
    assert cert.cert_status == "certificate_verified" and not cert.lint_warnings
    assert len(cert.required_theorems) == len(cert.axioms_by_theorem) == 5
    assert all(set(ax) <= {"propext", "Quot.sound", "Classical.choice"}
               for ax in cert.axioms_by_theorem.values())
    for path in map(Path, (cert.statement_path, cert.proof_path, cert.manifest_path)):
        data = path.read_bytes()
        try:
            path.write_bytes(data + b"\n")
            verify_certificate(model, result["optimization"], oed_result=result["oed"], out_dir=path.parent)
        except ValueError as exc:
            assert "hash lock mismatch" in str(exc)
        else:
            raise AssertionError("tampered certificate accepted")
        finally:
            path.write_bytes(data)


def check_lab(result):
    lab = result["roundtrip"]
    if lab["status"] == "not_run":
        print("FormalChemLab round-trip: not_run")
        return
    best = result["optimization"].dominating_candidates[0]
    settings = lab["settings"]
    assert F(settings["current_density_A_cm2"]) * 1000 == best.operating_point["j_on"] == 18
    assert F(settings["t_on"]) == best.operating_point["t_on"]
    assert I(*settings["voltage"]) == best.intervals["V_cell"]
    assert len(result["imported_observations"]) == len(result["next_calibration_experiments"])
    for record, obs in zip(lab["records"], result["imported_observations"], strict=True):
        assert len(record) == 18 and record["provenance_tier"] == obs.evidence_tier == "simulated_benchmark"
        assert import_experiment_observation_v2(record, conditions_meta=obs.conditions_meta) == obs
    assert lab["status"] == "ok" and not lab["live"]
    assert not lab["actual"]["material_mismatches"] and not lab["actual"]["barrier_gaps"]
    assert lab["actual"]["claim_scope"] == "partial_model_only"
    validate_lab_contract(lab["feedback"])
    assert lab["ingestion"]["has_blocking_falsification"]
    assert lab["ingestion"]["falsified_pairs"] == ["LiNTf2::PtAu_HOR"]


def check_release(model, temp):
    training, _ = observations()
    a, b = hypotheses(model)
    sa, sb = (invert_parameters(m, training, discrepancy_delta=DELTA) for m in (a, b))
    base = point(L_gap=2)
    best = point(L_gap=1, j_on=18, t_on=2, t_rest=32, c_EtOH=86)
    raw = [evaluate_robust(m, s, base, objective_name="FE", discrepancy_delta={}).objective_interval
           for m, s in ((a, sa), (b, sb))]
    assert raw[0].gap(raw[1]) > 0
    for points in ([base], [point(p_gas="1.08")]):
        oed = design_discriminating_experiment(a, sa, b, sb, points, observable_name="FE")
        assert not oed.discriminating and oed.max_gap == 0 and oed.recommended_point is None
        try:
            export_discrimination_task_v2([], oed)
        except ValueError as exc:
            assert str(exc) == "no discriminating experiment"
        else:
            raise AssertionError("non-discriminating task exported")

    # Synthetic fixtures exercise eligibility rules only. No experimental data are claimed.
    complete = replace(a, unmodeled_gaps=(), default_fallbacks=(), dropped_declarations=())
    local = replace(training[0], evidence_tier="wet_lab_local", evidence_strength="replicate_measured",
                    blank_verified=True, source="benchmark eligibility fixture", dataset_doi="fixture")
    validation = replace(training[1], observation_id="independent", batch_id="separate",
                         operating_point=base, evidence_tier="wet_lab_local", source=local.source,
                         dataset_doi="fixture")

    def pipeline(name, rows, holdout=()):
        return run_v2_pipeline(complete, rows, holdout_observations=holdout, discrepancy_delta=DELTA,
            candidate_points=[best], baseline_point=base, objective_name="r_NH3", failure_observable="FE",
            failure_threshold=F(2, 5), out_dir=Path(temp) / name)

    for material in ("Cu/SSC", "unknown"):
        mixed = replace(validation, conditions_meta=dict(local.conditions_meta, cathode_material=material))
        try:
            pipeline("mixed", [local, mixed])
        except ValueError as exc:
            assert "cathode_material" in str(exc)
        else:
            raise AssertionError("mixed materials admitted")
    for stage, status, holdout in (
        ("needs_local_calibration", "blocked_pending_local_validation", ()),
        ("needs_local_calibration", "blocked_pending_local_validation", (replace(validation, batch_id=""),)),
        ("needs_local_calibration", "blocked_pending_local_validation", (replace(validation, evidence_tier="literature"),)),
        ("local_validation_failed", "blocked_holdout_mismatch", (replace(validation, measured_interval=I(0, 0)),)),
        ("recommendation_candidate", "certified_recommendation", (validation,))):
        result = pipeline(stage + "_" + str(len(holdout)) + "_" + (holdout[0].evidence_tier if holdout else "none")
                          + "_" + (holdout[0].batch_id if holdout else "none"), [local], holdout)
        assert (result["evidence_stage"], result["recommendation_status"]) == (stage, status)
        released = status == "certified_recommendation"
        assert result["recommended_operating_point"] == (best if released else None)
        assert result["lab"]["system_ref"]["claim_scope"] == (
            "candidate_for_lab_protocol_review" if released else "partial_model_only")
        assert "oed_separation_certified" not in result["certificate"].required_theorems
        print(stage, status, flush=True)
    no_winner = run_v2_pipeline(complete, [local], holdout_observations=(validation,), discrepancy_delta=DELTA,
        candidate_points=[base], baseline_point=point(), objective_name="r_NH3", failure_observable="FE",
        failure_threshold=F(2, 5), out_dir=Path(temp) / "no_winner")
    assert (no_winner["evidence_stage"], no_winner["recommendation_status"]) == (
        "recommendation_candidate", "blocked_no_dominating_candidate")
    assert no_winner["recommended_operating_point"] is None
    assert "hardware_bounds_satisfied" not in no_winner["certificate"].required_theorems
    sample_obs = export_experiment_observation_v2(local, complete, system_id="li-nrr", provenance_tier="wet_lab")
    for bad in (dict(sample_obs, anomaly_preserved=False), sample_obs):
        try:
            import_experiment_observation_v2(bad, expected_data_sha256="0" * 64 if bad is sample_obs else None)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid experiment_observation@2 accepted")


def main():
    root = Path(__file__).resolve().parents[1]
    subprocess.run([sys.executable, "-m", "formalchemgen", "doctor"], check=True, cwd=root)
    model = build_model()
    check_inversion(model)
    with tempfile.TemporaryDirectory() as temp:
        check_release(model, temp)
        result = run(temp)
        print(json.dumps(summary(result), sort_keys=True), flush=True)
        check_cover(model, result["feasible_set"])
        check_report(result)
        check_paired(model, result)
        check_certificate(model, result)
        check_lab(result)
        subprocess.run([sys.executable, "-m", "formalchemgen", "validate-lab-contract",
                        Path(temp) / "system_ref.json"], check=True)
    subprocess.run(["git", "diff", "--check"], cwd=root, check=True)
    print("v2 core benchmark passed")


if __name__ == "__main__":
    main()
