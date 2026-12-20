"""Inference, validation, finite design, Lean certification and Lab interchange."""
import json
from pathlib import Path

from .audit import audit_experiment_conditions, propose_local_calibration_plan
from .cert import certify_v2_run
from .inversion import InversionBudget, invert_parameters, validate_out_of_sample
from .lab_bridge import (export_discrimination_task_v2, export_model_discrepancy_cert_v2,
                         export_observations_v2, export_parameter_intervals_v2, export_system_ref_v2)
from .optimize import design_discriminating_experiment, optimize_operating_window


def run_v2_pipeline(model, observations, *, discrepancy_delta, candidate_points, baseline_point,
                    objective_name, failure_observable, failure_threshold, out_dir, holdout_observations=(),
                    extra_min_bounds=None, budget=InversionBudget(), oed_models=None, oed_observable=None,
                    formalchem_root=None, timeout=180, holdout_prediction_bounds=None, external_references=(),
                    dominance_mode="uncoupled", paired_refinement_budget=512, skip_lean: bool = False):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    training, holdout = tuple(observations), tuple(holdout_observations)
    ids = [o.observation_id for o in training + holdout]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate observation or holdout leakage")
    audit = audit_experiment_conditions(model, training, holdout, external_references=external_references)
    (out / "audit.json").write_text(audit.canonical_json())
    if audit.unmodeled_varying_conditions:
        raise ValueError(f"unmodeled varying conditions: {audit.unmodeled_varying_conditions}")
    holdout = tuple(o for o in holdout if o.observation_id not in audit.excluded_holdout_ids)
    feasible = invert_parameters(model, training, discrepancy_delta=discrepancy_delta, budget=budget)
    (out / "inversion.json").write_text(feasible.canonical_json())
    result = dict(feasible_set=feasible, audit_report=audit)
    if feasible.status != "feasible":
        return result
    rows = validate_out_of_sample(model, feasible, holdout, discrepancy_delta=discrepancy_delta,
                                  prediction_bounds=holdout_prediction_bounds)
    qualified = any(o.evidence_tier == "wet_lab_local" and o.evidence_strength == "replicate_measured"
                    and o.blank_verified for o in training)
    training_batches = {o.batch_id for o in training if o.batch_id}
    independent = any(o.evidence_tier == "wet_lab_local" and bool(o.batch_id)
                      and o.batch_id not in training_batches for o in holdout)
    status = "blocked_pending_local_validation"
    if any(not r.consistent for r in rows):
        stage, status = "local_validation_failed", "blocked_holdout_mismatch"
    elif not qualified and all(o.evidence_tier == "literature" for o in training):
        stage = "literature_only"
    elif (not qualified or not independent or model.unmodeled_gaps or model.default_fallbacks
          or model.dropped_declarations):
        stage = "needs_local_calibration"
    else:
        stage, status = "recommendation_candidate", "certified_recommendation"
    points = tuple(candidate_points)
    report = optimize_operating_window(model, feasible, points, baseline_point=baseline_point,
        objective_name=objective_name, failure_observable=failure_observable,
        failure_threshold=failure_threshold, extra_min_bounds=extra_min_bounds,
        external_references=audit.external_references, dominance_mode=dominance_mode,
        paired_refinement_budget=paired_refinement_budget)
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
        lab.update(hypotheses=refs)
        if oed.discriminating:
            lab["discrimination_task"] = export_discrimination_task_v2(refs, oed)
        (out / "oed.json").write_text(oed.canonical_json())
    (out / "optimization.json").write_text(report.canonical_json())
    (out / "holdout.json").write_text(json.dumps([r.to_canonical_dict() for r in rows], indent=2))
    cert = None
    if not skip_lean:
        cert = certify_v2_run(model, report, oed_result=oed, out_dir=out / "lean",
                              formalchem_root=formalchem_root, timeout=timeout)
    if status == "certified_recommendation" and not report.dominating_candidates:
        status = "blocked_no_dominating_candidate"
    if skip_lean and status == "certified_recommendation":
        status = "blocked_pending_lean_certification"
    released = status == "certified_recommendation"
    recommendation = report.dominating_candidates[0].operating_point if released else None
    plan = ()
    if not released and status != "blocked_pending_lean_certification":
        plan = propose_local_calibration_plan(report, audit_report=audit, oed_result=oed)
    result.update(evidence_stage=stage, recommendation_status=status, recommended_operating_point=recommendation,
                  diagnostic_candidates=() if released else report.dominating_candidates,
                  next_calibration_experiments=plan)
    decision = dict(evidence_stage=stage, recommendation_status=status,
                    recommended_operating_point=dict(recommendation) if released else None,
                    diagnostic_candidates=[e.to_canonical_dict() for e in result["diagnostic_candidates"]],
                    next_calibration_experiments=[dict(e, operating_point=dict(e["operating_point"])) for e in plan])
    (out / "decision.json").write_text(json.dumps(decision, default=str, indent=2))
    ref = export_system_ref_v2(model, cert_result=cert, evidence_block=None if released else status)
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
