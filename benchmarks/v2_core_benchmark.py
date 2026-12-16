"""Deterministic acceptance checks for the exact v2 pipeline."""
from dataclasses import replace
from fractions import Fraction as F
from pathlib import Path
import json
import subprocess
import sys
import tempfile

from examples.nature2024_li_nrr_v2.run_case import (DELTA, build_model, observations, point, run, summary)
from formalchemgen.cert import verify_certificate
from formalchemgen.constraints import screen_box_linear_relaxation, screen_operating_point
from formalchemgen.intervals import RatInterval as I
from formalchemgen.inversion import InversionBudget, invert_parameters
from formalchemgen.lab_bridge import validate_lab_contract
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
        p = dict(theta_conv=F(conv), theta_her=F(her), theta_w=F("1.7"), theta_V0=F("3.2"))
        for obs in training + observations()[1][:2]:
            y = model.observable(obs.observable_name).evaluate_point(p, obs.operating_point)
            assert (obs.measured_interval - DELTA[obs.observable_name]).contains(y)
        assert any(all(box[k].contains(v) for k, v in p.items()) for box in feasible.outer)


def check_report(result):
    report = result["optimization"]
    rows = {r.observation_id: r for r in result["holdout"]}
    assert rows["300h"].consistent and rows["high_V"].consistent
    assert not rows["high_FE"].consistent
    assert not rows["high_FE"].outer_envelope.disjoint(rows["high_FE"].measured_interval)
    # Outer overlap is necessary only. Shared training constraints tighten high-current FE.
    assert result["diagnostics"]["high_FE"]["inconsistent"]
    assert result["diagnostics"]["discrepancy_adjusted"]
    assert report.dominating_candidates and report.kinetic_failure_controls
    for e in report.dominating_candidates:
        assert e.admissible and e.objective_interval.lower > report.baseline_eval.objective_interval.upper
        assert e.intervals["FE"].lower >= F(1, 2) and e.intervals["V_cell"].upper <= F("4.5")
    assert all(e.admissible and e.intervals["FE"].upper < F(".4") for e in report.kinetic_failure_controls)
    rejected = report.hardware_infeasible_controls
    assert any(e.operating_point["L_gap"] == 4 and e.operating_point["j_on"] == 30
               and "voltage_limit" in e.safety_violations and not e.admissible for e in rejected)
    assert {"gas_over", "water_limit"} <= {k for e in rejected for k in e.unsat_core}
    oed = result["oed"]
    assert oed.max_gap == oed.interval_a.gap(oed.interval_b) > 0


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
    assert lab["status"] == "ok" and not lab["live"]
    assert not lab["actual"]["material_mismatches"] and not lab["actual"]["barrier_gaps"]
    assert lab["actual"]["claim_scope"] == "partial_model_only"
    validate_lab_contract(lab["feedback"])
    assert lab["ingestion"]["has_blocking_falsification"]
    assert lab["ingestion"]["falsified_pairs"] == ["LiNTf2::PtAu_HOR"]


def main():
    root = Path(__file__).resolve().parents[1]
    subprocess.run([sys.executable, "-m", "formalchemgen", "doctor"], check=True, cwd=root)
    model = build_model()
    check_inversion(model)
    with tempfile.TemporaryDirectory() as temp:
        result = run(temp)
        print(json.dumps(summary(result), sort_keys=True), flush=True)
        check_cover(model, result["feasible_set"])
        check_report(result)
        check_certificate(model, result)
        check_lab(result)
        subprocess.run([sys.executable, "-m", "formalchemgen", "validate-lab-contract",
                        Path(temp) / "system_ref.json"], check=True)
    subprocess.run(["git", "diff", "--check"], cwd=root, check=True)
    print("v2 core benchmark passed")


if __name__ == "__main__":
    main()
