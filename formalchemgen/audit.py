"""Condition comparability and calibration planning, independent of the optimizer."""
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction

from .canonical import CanonicalMixin, items_view
from .intervals import RatInterval


@dataclass(frozen=True)
class ExternalReference(CanonicalMixin):
    reference_id: str
    label: str
    observable_name: str
    measured_interval: RatInterval
    unit: str
    regime_kind: str
    changed_factors: tuple[str, ...]
    duration_s: Fraction | None
    replicates: int | None
    blank_verified: bool
    source: str


@dataclass(frozen=True)
class ExternalReferenceComparison(CanonicalMixin):
    reference_id: str
    label: str
    regime_kind: str
    reference_interval: RatInterval
    candidate_interval: RatInterval | None
    beats_reference: bool
    notes: str


@dataclass(frozen=True)
class ConditionAuditReport(CanonicalMixin):
    training_meta_keys: tuple
    unmodeled_varying_conditions: tuple
    unknown_meta_fields: tuple
    shared_batch_groups: Mapping
    confounded_references: tuple
    external_references: tuple
    summary: str
    excluded_holdout_ids: tuple = ()


def audit_experiment_conditions(model, training, holdout=(), *, external_references=()):
    training, holdout = tuple(training), tuple(holdout)
    refs = tuple(external_references)
    keys = sorted({k for o in training for k in o.conditions_meta})
    modeled = {v.name for v in model.operating_vars}

    def values(rows, key):
        return {o.conditions_meta.get(key, "unknown") for o in rows}

    unknown = tuple(sorted(k for k in {k for o in training + holdout for k in o.conditions_meta}
                           if "unknown" in values(training + holdout, k)))
    varying = tuple(k for k in keys if k not in modeled and
                    ("unknown" in values(training, k) or len(values(training, k)) > 1))
    batches = defaultdict(list)
    for obs in training + holdout:
        if obs.batch_id:
            batches[obs.batch_id].append(obs.observation_id)
    shared = items_view((k, tuple(v)) for k, v in batches.items() if len(v) > 1)
    excluded = tuple(o.observation_id for o in holdout if any(
        values(training, k) != {o.conditions_meta.get(k, "unknown")}
        for k in (set(keys) | o.conditions_meta.keys()) - modeled))
    # Multiple simultaneous changes lack an isolated contrast. Preserve the full evidence.
    confounded = tuple(r for r in refs if len(set(r.changed_factors)) > 1)
    summary = (f"{len(shared)} shared batches (correlated observations), "
               f"{len(excluded)} excluded holdouts, {len(confounded)} confounded references")
    return ConditionAuditReport(tuple(keys), varying, unknown, shared, confounded, refs, summary, excluded)


def propose_local_calibration_plan(report, *, audit_report, oed_result=None, max_points=3):
    base = report.baseline_eval.operating_point
    plan = []

    def add(point, purpose):
        if len(plan) < max_points and all(row["operating_point"] != point for row in plan):
            plan.append(dict(purpose=purpose, operating_point=point))

    contrasts = [e.operating_point for e in report.evaluations if e.admissible
                 and sum(e.operating_point[k] != v for k, v in base.items()) == 1]
    if report.baseline_eval.admissible:
        add(base, "Replicate baseline with calibration check and blank control")
    elif contrasts:
        add(contrasts.pop(0), "Safe single-factor baseline variant with calibration check and blank control")
    if report.kinetic_failure_controls:
        add(report.kinetic_failure_controls[0].operating_point, "Hardware-safe kinetic failure control")
    if oed_result and oed_result.discriminating and any(
            e.admissible and e.operating_point == oed_result.recommended_point for e in report.evaluations):
        add(oed_result.recommended_point, "Discriminate hypotheses on " + oed_result.observable_name)
    for point in contrasts:
        add(point, "Single-factor contrast against baseline")
    return tuple(plan)
