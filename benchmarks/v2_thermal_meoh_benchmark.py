"""Deterministic thermal methanol acceptance benchmark, with offline Lab evidence."""
from fractions import Fraction as F
from pathlib import Path
import json
import sys
import tempfile

# Resolve the case from this checkout even with an older editable package list.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples.cma2025_thermal_meoh_v2.run_case import (
    BASE, C_BED, DELTA, META, S_MEOH, STY, STY_CONST, T_PEAK, X_CO2, build_model, observations,
    point, run, summary)
from formalchemgen.intervals import RatInterval as I
from formalchemgen.lab_bridge import import_experiment_observation_v2, validate_lab_contract
from v2_core_benchmark import check_certificate


def check_report(result):
    feasible = result["feasible_set"]
    assert feasible.status == "feasible" and feasible.stop_reason == "converged"
    assert 0 < feasible.inner_volume_ratio <= feasible.outer_volume_ratio < 1
    training, held = observations()
    assert len(training) == 4 and len(held) == 2
    assert not {o.batch_id for o in training}.intersection(o.batch_id for o in held)
    assert all(o.operating_point["GHSV"] == 28000 for o in training)
    assert all(o.operating_point == BASE and o.operating_point["GHSV"] * 4 == 28000 for o in held)
    assert {o.observable_name for o in held} == {X_CO2, S_MEOH}
    assert [r.observation_id for r in result["holdout"]] == [o.observation_id for o in held]
    assert all(r.consistent for r in result["holdout"])
    assert result["evidence_stage"] == "literature_only"
    assert result["recommendation_status"] == "blocked_pending_local_validation"
    assert result["recommended_operating_point"] is None
    assert result["lab"]["system_ref"]["claim_scope"] == "partial_model_only"
    plan = result["next_calibration_experiments"]
    assert plan and "calibration check and blank control" in plan[0]["purpose"]
    assert all("EIS/HFR" not in row["purpose"] and "¹⁵N₂" not in row["purpose"] for row in plan)

    report = result["optimization"]
    assert report.dominance_mode == "uncoupled" and report.objective_name == STY
    assert report.failure_observable == S_MEOH and report.failure_threshold == F("0.20")
    base = report.baseline_eval
    assert base.admissible and base.operating_point == BASE and base.intervals[T_PEAK].upper <= 573
    assert len(report.evaluations) <= 60
    for e in (base, *report.evaluations):
        if e.unsat_core:
            continue
        u = e.operating_point
        assert e.intervals[X_CO2] == e.model_intervals[X_CO2] + DELTA[X_CO2]
        assert e.intervals[S_MEOH] == e.model_intervals[S_MEOH] + DELTA[S_MEOH]
        rate = u["GHSV"] * STY_CONST * e.intervals[X_CO2] * e.intervals[S_MEOH]
        assert e.objective_interval == e.intervals[STY] == rate
        assert e.intervals[T_PEAK] == u["T_K"] + C_BED * rate + DELTA[T_PEAK]
    diagnostics = result["diagnostics"]
    assert diagnostics["paired_winners"] >= diagnostics["uncoupled_winners"] == len(report.dominating_candidates) > 0
    for e in report.dominating_candidates:
        assert e.admissible and e.objective_interval.lower > base.objective_interval.upper
        assert e.intervals[T_PEAK].upper <= 573 and e.intervals[S_MEOH].lower >= F("0.20")
    assert report.kinetic_failure_controls
    assert all(e.admissible and e.intervals[S_MEOH].upper < F("0.20") for e in report.kinetic_failure_controls)
    rejected = report.hardware_infeasible_controls
    for u, reason in ((point(T_cool_K=520), "thermal_drive_upper"), (point(dP_bed_bar="2.5"), "bed_dp_limit"),
                      (point(P_bar=95), "pressure_design_limit")):
        assert any(e.operating_point == u and e.unsat_core == (reason,) for e in rejected)
    assert any(e.safety_violations == ("cu_sintering_bed_temp_limit",) and e.intervals[T_PEAK].upper > 573
               for e in rejected)
    rejection = diagnostics["cma600_rejection"]
    assert "unmodeled varying conditions" in rejection and "calcination_temp_C" in rejection
    baseline, *external = report.external_comparisons
    assert baseline.beats_reference and baseline.reference_interval == base.objective_interval
    assert {r.reference_id: r.reference_interval for r in external} == {
        "cma600_300c": I("0.370", "0.370"), "wang2017_zno_zro2": I("0.676", "0.738")}
    assert all(r.beats_reference is False and r.candidate_interval == report.dominating_candidates[0].intervals[STY]
               for r in external)
    oed = result["oed"]
    assert oed.observable_name == S_MEOH and oed.discriminating
    assert oed.max_gap == oed.interval_a.gap(oed.interval_b) > 0


def check_lab(result):
    lab = result["roundtrip"]
    if lab["status"] == "not_run":
        assert lab["reason"] in ("Lab interpreter unavailable", "Lab fixed-bed reactor_thermal protocol compiler unavailable")
        print("FormalChemLab round-trip: not_run", lab["reason"])
        return
    assert lab["status"] == "ok" and not lab["live"]
    assert lab["actual"]["material_mismatches"] == {} and lab["actual"]["barrier_gaps"] == []
    assert lab["actual"]["claim_scope"] == "partial_model_only"
    assert lab["certificate"]["verdict"] == "compiled_safe"
    assert [s["operation"] for s in lab["protocol"]["steps"]] == [
        "catalyst_reduction", "pressurize_reactor", "fixed_bed_catalysis", "depressurize_and_cool"]

    def rational(value):
        return F(value["num"], value["den"])

    best = result["diagnostic_candidates"][0]
    u = best.operating_point
    fixed = lab["handoff"]["operating_setpoints"]
    assert fixed["catalyst_material_ids"] == ["CuMn_Al2O3"] and fixed["feed_material_ids"] == ["CO2", "H2"]
    for key, name in (("temperature_K", "T_K"), ("pressure_bar", "P_bar"),
                      ("space_velocity_per_h", "GHSV"), ("jacket_setpoint_K", "T_cool_K")):
        assert rational(fixed[key]) == u[name]
    env = lab["handoff"]["operating_envelope"]
    assert rational(env["max_thermal_drive_K"]) == 20
    assert rational(env["horizon_s"]) == 3600 and rational(env["dwell_s"]) == 60
    bounds = {b["channel"]: I(rational(b["lo"]), rational(b["hi"])) for b in env["bounds"]}
    assert bounds["bed_temp_K"] == best.intervals[T_PEAK].hull(I.from_point(u["T_K"]))
    assert bounds["reactor_pressure_bar"] == I(1, u["P_bar"])
    assert len(lab["records"]) == len(result["next_calibration_experiments"]) > 0
    for record, obs in zip(lab["records"], result["imported_observations"], strict=True):
        assert record["schema"] == "experiment_observation@2" and record["system_id"] == "thermal-meoh"
        assert record["provenance_tier"] == obs.evidence_tier == "simulated_benchmark"
        assert import_experiment_observation_v2(record, conditions_meta=META) == obs
    validate_lab_contract(lab["feedback"])
    assert lab["feedback"]["schema"] == "discovery_feedback@2"
    assert lab["pair"]["status"] == "falsified_at_conditions"
    assert lab["ingestion"]["falsified_pairs"] == ["CuMn_Al2O3::SO2"]


def main():
    with tempfile.TemporaryDirectory() as tmp:
        result = run(tmp)
        print(json.dumps(summary(result), sort_keys=True), flush=True)
        check_report(result)
        model = build_model()
        assert len(model.species) == 6 and all(s.charge == s.sites == 0 for s in model.species)
        assert [r.name for r in model.reactions] == ["co2_to_meoh", "rwgs", "methanation"]
        assert model.observable(STY).unit == "g/g_cat/h"
        cert = result["certificate"]
        assert "Chemlib.Foundations.Stoichiometry.ElementBalanced" in Path(cert.statement_path).read_text()
        assert set(cert.required_theorems) == {
            "stoichiometry_balanced", "hardware_bounds_satisfied", "robust_dominance_certified",
            "failure_control_certified", "oed_separation_certified"}
        assert set().union(*cert.axioms_by_theorem.values()) == {"propext", "Quot.sound", "Classical.choice"}
        check_certificate(model, result)
        check_lab(result)
    print("v2 thermal MeOH benchmark passed")


if __name__ == "__main__":
    main()
