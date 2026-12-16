"""Inference, validation, finite design, Lean certification and Lab interchange."""
import json
from pathlib import Path

from .cert import certify_v2_run
from .inversion import InversionBudget, invert_parameters, validate_out_of_sample
from .lab_bridge import (export_discrimination_task_v2, export_model_discrepancy_cert_v2,
                         export_observations_v2, export_parameter_intervals_v2, export_system_ref_v2)
from .optimize import design_discriminating_experiment, optimize_operating_window


def run_v2_pipeline(model, observations, *, discrepancy_delta, candidate_points, baseline_point,
                    objective_name, failure_observable, failure_threshold, out_dir, holdout_observations=(),
                    extra_min_bounds=None, budget=InversionBudget(), oed_models=None, oed_observable=None,
                    formalchem_root=None, timeout=180, holdout_prediction_bounds=None):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    training, holdout = tuple(observations), tuple(holdout_observations)
    ids = [o.observation_id for o in training + holdout]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate observation or holdout leakage")
    feasible = invert_parameters(model, training, discrepancy_delta=discrepancy_delta, budget=budget)
    (out / "inversion.json").write_text(feasible.canonical_json())
    result = dict(feasible_set=feasible)
    if feasible.status != "feasible":
        return result
    rows = validate_out_of_sample(model, feasible, holdout, discrepancy_delta=discrepancy_delta,
                                  prediction_bounds=holdout_prediction_bounds)
    points = tuple(candidate_points)
    report = optimize_operating_window(model, feasible, points, baseline_point=baseline_point,
        objective_name=objective_name, failure_observable=failure_observable,
        failure_threshold=failure_threshold, extra_min_bounds=extra_min_bounds)
    oed = None
    lab = {}
    if oed_models is not None:
        a, b = oed_models
        sets = [invert_parameters(m, training, discrepancy_delta=discrepancy_delta, budget=budget)
                for m in (a, b)]
        if any(s.status != "feasible" for s in sets):
            raise ValueError("unresolved or falsified OED hypothesis")
        oed = design_discriminating_experiment(a, sets[0], b, sets[1], points, observable_name=oed_observable)
        refs = [export_system_ref_v2(m, cert_result=None, screen_status="unknown") for m in (a, b)]
        lab.update(hypotheses=refs, discrimination_task=export_discrimination_task_v2(refs, oed))
        (out / "oed.json").write_text(oed.canonical_json())
    (out / "optimization.json").write_text(report.canonical_json())
    (out / "holdout.json").write_text(json.dumps([r.to_canonical_dict() for r in rows], indent=2))
    cert = certify_v2_run(model, report, oed_result=oed, out_dir=out / "lean",
                          formalchem_root=formalchem_root, timeout=timeout)
    ref = export_system_ref_v2(model, cert_result=cert)
    params = export_parameter_intervals_v2(ref, feasible, model)
    evidence = export_observations_v2(training + holdout, model)
    certs = []
    for obs, record in zip(training + holdout, evidence, strict=True):
        spec = model.observable(obs.observable_name)
        predictions = iter(spec.enclose(box, obs.operating_point) for box in feasible.outer)
        prediction = next(predictions)
        for value in predictions:
            prediction = prediction.hull(value)
        if obs in holdout and holdout_prediction_bounds and obs.observation_id in holdout_prediction_bounds:
            prediction = prediction.intersect(holdout_prediction_bounds[obs.observation_id])
        certs.append(export_model_discrepancy_cert_v2(ref, params, [record], cert_id=obs.observation_id,
            operating_domain=record["operating_conditions"], prediction=prediction,
            discrepancy_delta=discrepancy_delta[spec.name]))
    lab.update(system_ref=ref, parameters=params, observations=evidence, discrepancy_certs=certs)
    for key, data in lab.items():
        (out / (key + ".json")).write_text(json.dumps(data, sort_keys=True, indent=2))
    result.update(holdout=rows, optimization=report, oed=oed, certificate=cert, lab=lab)
    return result
