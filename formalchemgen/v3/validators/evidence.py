"""Separate advisory simulations, calibration evidence and falsification."""

from dataclasses import dataclass
from typing import Callable

from ...audit import audit_experiment_conditions
from ...inversion import InversionBudget, invert_parameters, validate_out_of_sample
from ...model import MechanisticModel, Observation, OperatingVariable, ParameterSpec
from ..contracts import canonical_sha256, decode_rat
from .physical import compile_outputs, interval


@dataclass(frozen=True)
class EvidenceBatch:
    """Only a trusted external custody verifier may attest local observations.

    It receives the candidate digest and the complete observation. A claim
    inside observation metadata is never a custody attestation.
    """
    training: tuple[Observation, ...]
    holdout: tuple[Observation, ...] = ()
    custody_check: Callable[[str, Observation], bool] | None = None
    budget: InversionBudget = InversionBudget()

    def __post_init__(self):
        object.__setattr__(self, "training", tuple(self.training))
        object.__setattr__(self, "holdout", tuple(self.holdout))

    def digest(self):
        if not (self.training or self.holdout):
            return None

        def encode(rows):
            return [r.to_canonical_dict() if isinstance(r, Observation) else r for r in rows]

        return canonical_sha256(dict(training=encode(self.training), holdout=encode(self.holdout)))


def envelope_conflict(request, response):
    """Compare in output port units, ignoring any untrusted consistency label."""
    points = {p["point_id"]: p.get("formal_envelopes") or {} for p in request["points"]}
    for row in response["results"]:
        if row["status_code"] != "ok" or not row["applicability"]["allow_prediction"]:
            continue
        envelopes = points[row["point_id"]]
        for name, pred in row["predictions"].items():
            bounds = pred["uncertainty_interval"]
            if bounds and name in envelopes and interval(bounds).disjoint(interval(envelopes[name])):
                return True
    return False


def _model(record):
    return MechanisticModel(
        name=record["hypothesis_id"], domain_tag=record["domain_tag"],
        parameters=tuple(ParameterSpec(p["name"], interval(p["prior"]), p["unit_binding"]["unit"],
                                       p["provenance"]) for p in record["parameters"]),
        operating_vars=tuple(OperatingVariable(v["name"], interval(v["bounds"]), v["unit_binding"]["unit"])
                             for v in record["operating_vars"]),
        observables=compile_outputs(record))


def _tier(row):
    if isinstance(row, Observation):
        return "lab_measured" if row.evidence_tier == "wet_lab_local" else row.evidence_tier
    if isinstance(row, dict) and "schema" not in row and "predictions" not in row:
        tier = row.get("provenance_tier")
        return tier if type(tier) is str else None
    return None


def _eligible(model, record, obs):
    if (not obs.observation_id or obs.operating_point.keys() != {v.name for v in model.operating_vars}
            or any(not v.bounds.contains(obs.operating_point[v.name]) for v in model.operating_vars)
            or obs.bound_interpretation not in ("hard_bound", "standard_uncertainty", "expanded_uncertainty")
            or (obs.bound_interpretation == "hard_bound") != (obs.coverage_factor is None)
            or (obs.coverage_factor is not None and obs.coverage_factor <= 0)):
        return False
    for c in record["linear_constraints"]:
        if any(k not in obs.operating_point for k, _ in c["terms"]):
            # SIVIA here does not contract correlations between parameter priors.
            return False
        if sum(obs.operating_point[k] * decode_rat(w) for k, w in c["terms"]) > decode_rat(c["rhs"]):
            return False
    return True


def _analyze(record, batch, unresolved, reasons, measured):
    training, holdout = batch.training, batch.holdout
    rows = training + holdout
    if measured:
        try:
            attested = batch.custody_check and all(
                isinstance(o, Observation) and _tier(o) == "lab_measured"
                and batch.custody_check(record["candidate_sha256"], o) is True for o in rows)
        except (OSError, ValueError, RuntimeError):
            attested = False
        if not attested:
            reasons.add("L3_CUSTODY_NOT_ATTESTED")
            return "provisional_calibration_needed"
    model = _model(record)
    if (not training or len({o.observation_id for o in rows}) != len(rows)
            or not all(_eligible(model, record, o) for o in rows)):
        return "provisional_calibration_needed"
    audit = audit_experiment_conditions(model, training, holdout)
    if audit.unmodeled_varying_conditions or audit.unknown_meta_fields or audit.excluded_holdout_ids:
        reasons.add("L3_UNMODELED_CONDITION_MIXING")
        return "provisional_calibration_needed"
    if measured and not all(o.blank_verified and o.evidence_strength == "replicate_measured"
                            and o.batch_id for o in rows):
        return "provisional_calibration_needed"
    if {o.batch_id for o in training} & {o.batch_id for o in holdout}:
        return "provisional_calibration_needed"
    delta = {o["name"]: interval(o["discrepancy_delta"]) for o in record["observables"]}
    feasible = invert_parameters(model, training, discrepancy_delta=delta, budget=batch.budget)
    if feasible.status == "indeterminate" or feasible.stop_reason == "budget_exhausted":
        reasons.add("L3_SIVIA_INDETERMINATE")
        return "indeterminate"
    mismatch = False
    if feasible.outer:
        checks = validate_out_of_sample(model, feasible, holdout, discrepancy_delta=delta)
        mismatch = any(not check.consistent for check in checks)
        if mismatch:
            reasons.add("L3_HOLDOUT_MISMATCH")
    if mismatch or not feasible.outer:
        if measured and not unresolved and all(o.bound_interpretation == "hard_bound" for o in rows):
            reasons.add("L3_SIVIA_FALSIFIED_HARD_BOUND")
            return "empirical_falsified"
        reasons.add("L3_INCONSISTENT_AT_COVERAGE")
        return "inconsistent_at_coverage"
    if (not measured or not holdout or unresolved or reasons
            or {o.observable_name for o in training} != {o.observable_name for o in holdout}):
        return "provisional_calibration_needed"
    return "verified_wet_lab"


def evaluate_evidence(record, batch, *, exchanges=(), oracle_error=None):
    unresolved = {item for items in record["unresolved_assumptions"].values() for item in items}
    # Neither linear feasibility nor the current stoichiometry proof templates
    # discharge a nonlinear safety specification.
    unresolved.update("safety:" + spec["constraint_id"] for spec in record["safety_specs"])
    reasons = set()
    observations = batch.training + batch.holdout
    tiers = {_tier(o) for o in observations}
    measured = "lab_measured" in tiers
    if any(envelope_conflict(req, res) for req, res in exchanges):
        reasons.add("L3_ORACLE_ENVELOPE_CONFLICT")
    if not tiers <= {"lab_measured", "real_experimental_time_series", "simulated_benchmark", "literature"}:
        oracle_error = "L3_PROVENANCE_SPOOFING_REJECTED"
    if oracle_error:
        reasons.add(oracle_error)
        status = "error_blocked"
    elif observations:
        try:
            if measured or all(isinstance(o, Observation) for o in observations):
                status = _analyze(record, batch, unresolved, reasons, measured)
        except (ValueError, KeyError, ArithmeticError, TypeError, OSError):
            status = "indeterminate"
            reasons.add("L3_SIVIA_INDETERMINATE")
        if not measured:
            if "real_experimental_time_series" in tiers:
                status = "provisional_calibration_needed"
            else:
                status = "provisional_sim_or_lit_only"
                reasons.add("L3_SIM_OR_LIT_ONLY_BLOCK")
    elif exchanges:
        status = "provisional_sim_or_lit_only"
        reasons.add("L3_SIM_OR_LIT_ONLY_BLOCK")
    else:
        status = "not_run"
        reasons.add("L3_NOT_RUN")
    if status == "provisional_calibration_needed":
        reasons.add("L3_CALIBRATION_NEEDED")
    return dict(status=status, reason_codes=sorted(reasons), unresolved_hard_assumptions=sorted(unresolved),
                has_lab_measured_evidence=measured)
