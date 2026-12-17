"""Deterministic CO2RR acceptance benchmark. No network or laboratory execution."""
from fractions import Fraction as F
from pathlib import Path
import json
import tempfile

from examples.xu2021_co2rr_v2.run_case import (
    BASE_SCALE, DELTA, FE, GAIN, RATE, SALT, build_model, observations, point, run, scale, summary)
from formalchemgen.intervals import RatInterval as I
from formalchemgen.lab_bridge import import_experiment_observation_v2, validate_lab_contract
from v2_core_benchmark import check_certificate


def check_report(result):
    training, held = observations()
    assert not {o.batch_id for o in training}.intersection(o.batch_id for o in held)
    assert [r.observation_id for r in result["holdout"]] == [o.observation_id for o in held]
    assert len(held) == 3 and all(r.consistent for r in result["holdout"])
    assert result["holdout"][-1].predicted_interval == I("3.4", "6.8")
    assert result["evidence_stage"] == "literature_only"
    assert result["recommendation_status"] == "blocked_pending_local_validation"
    assert result["recommended_operating_point"] is None
    assert result["lab"]["system_ref"]["claim_scope"] == "partial_model_only"
    assert all("¹⁵N₂" not in row["purpose"] for row in result["next_calibration_experiments"])
    report = result["optimization"]
    base = report.baseline_eval
    assert base.admissible and base.objective_interval == I(0, 0)
    assert report.objective_name == GAIN and report.dominating_candidates
    assert result["diagnostics"]["unpaired_winners"] == 0
    for e in report.dominating_candidates:
        u = e.operating_point
        assert e.admissible and u["V_op"] == point()["V_op"]
        assert e.intervals[FE] == e.model_intervals[FE] + DELTA[FE]
        assert e.intervals[RATE] == scale(u) * e.intervals[FE]
        assert e.intervals[RATE].lower <= base.intervals[RATE].upper
        assert e.intervals[FE].lower >= F(".45")
        assert e.intervals[SALT] == e.model_intervals[SALT] + DELTA[SALT]
        assert e.intervals[SALT].upper <= F("8.03")
        # Same peak, independent residuals of opposite sign at the lower bound.
        assert e.objective_interval == ((scale(u) - BASE_SCALE) * base.model_intervals[FE]
                                        + scale(u) * DELTA[FE] - BASE_SCALE * DELTA[FE])
        assert e.objective_interval.lower > 0
    assert report.kinetic_failure_controls
    assert all(e.admissible and e.intervals[FE].upper < F(".4") for e in report.kinetic_failure_controls)
    rejected = report.hardware_infeasible_controls
    assert any(e.operating_point == point(p_gas="1.1") and e.unsat_core == ("gas_over",) for e in rejected)
    for u in (point(t_regen=10), point(t_op=90, t_regen=25)):
        assert any(e.operating_point == u and "k2co3_solubility_limit" in e.safety_violations for e in rejected)
    baseline, *external = report.external_comparisons
    assert baseline.beats_reference and baseline.reference_interval == I(0, 0)
    assert {r.reference_id: r.reference_interval for r in external} == {
        "huang2021_acid": I(372, 372), "she2024_apma": I(129, 129)}
    for r in external:
        assert r.candidate_interval == report.dominating_candidates[0].intervals[RATE]
        assert not r.beats_reference and r.candidate_interval.upper < r.reference_interval.lower
    assert "cathode_material" in result["diagnostics"]["ag_rejection"]
    assert result["diagnostics"]["sodium_violations"] == ("na2co3_solubility_limit",)
    oed = result["oed"]
    assert oed.discriminating and oed.max_gap == oed.interval_a.gap(oed.interval_b) > 0


def check_lab(result):
    lab = result["roundtrip"]
    if lab["status"] == "not_run":
        assert lab["reason"] == "Lab interpreter unavailable"
        print("FormalChemLab round-trip: not_run")
        return
    assert lab["status"] == "ok" and not lab["live"]
    assert not lab["actual"]["material_mismatches"] and not lab["actual"]["barrier_gaps"]
    assert lab["actual"]["claim_scope"] == "partial_model_only"
    u = result["diagnostic_candidates"][0].operating_point
    assert all(F(lab["settings"][k]) == u[k] for k in ("t_op", "t_regen", "T"))
    assert F(lab["settings"]["current_density_A_cm2"]) == F(".172")
    assert len(lab["records"]) == len(result["next_calibration_experiments"]) > 0
    for record, obs in zip(lab["records"], result["imported_observations"], strict=True):
        assert record["schema"] == "experiment_observation@2"
        assert record["provenance_tier"] == obs.evidence_tier == "simulated_benchmark"
        assert import_experiment_observation_v2(record, conditions_meta=obs.conditions_meta) == obs
    validate_lab_contract(lab["feedback"])
    assert lab["pair"]["status"] == "falsified_at_conditions"
    assert lab["ingestion"]["falsified_pairs"] == ["Cu_PTFE::KOH"]


def main():
    with tempfile.TemporaryDirectory() as tmp:
        result = run(tmp)
        print(json.dumps(summary(result), sort_keys=True), flush=True)
        check_report(result)
        model = build_model()
        cert = result["certificate"]
        assert len(model.reactions) == 5 and "ElementBalanced" in Path(cert.statement_path).read_text()
        assert json.loads(Path(cert.manifest_path).read_text())["lean_toolchain"] == "leanprover/lean4:v4.36.0"
        check_certificate(model, result)
        check_lab(result)
    print("v2 CO2RR benchmark passed")


if __name__ == "__main__":
    main()
