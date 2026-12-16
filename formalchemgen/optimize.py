"""Finite-grid robust optimization and max-gap design over outer covers."""
from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction

from .canonical import CanonicalMixin, items_view, to_fraction
from .constraints import screen_operating_point
from .inversion import hull
from .intervals import RatInterval
from .model import exact_point


@dataclass(frozen=True)
class RobustEvaluation(CanonicalMixin):
    operating_point: Mapping
    admissible: bool
    intervals: Mapping
    objective_interval: RatInterval | None
    unsat_core: tuple
    safety_violations: tuple


def evaluate_robust(model, feasible_set, operating_point, *, objective_name):
    point = exact_point(operating_point)
    check = screen_operating_point(model, point)
    if check.status != "sat":
        return RobustEvaluation(point, False, {}, None, check.unsat_core, ())
    if not feasible_set.outer:
        raise ValueError("empty parameter set")
    # For scalar upper/lower bounds, checking the hull is equivalent to checking every leaf.
    ranges = hull({o.name: o.enclose(box, point) for o in model.observables}
                  for box in feasible_set.outer)
    violations = tuple(s.constraint_id for s in model.safety_specs
                       if (s.upper_bound is not None and ranges[s.observable_name].upper > s.upper_bound)
                       or (s.lower_bound is not None and ranges[s.observable_name].lower < s.lower_bound))
    return RobustEvaluation(point, not violations, items_view(ranges), ranges[objective_name], (), violations)


@dataclass(frozen=True)
class OptimizationReport(CanonicalMixin):
    baseline_eval: RobustEvaluation
    evaluations: tuple
    dominating_candidates: tuple
    kinetic_failure_controls: tuple
    hardware_infeasible_controls: tuple
    failure_observable: str
    failure_threshold: Fraction
    objective_name: str


def optimize_operating_window(model, feasible_set, candidate_points, *, baseline_point, objective_name,
                              failure_observable, failure_threshold, extra_min_bounds=None):
    def evaluate(point):
        return evaluate_robust(model, feasible_set, point, objective_name=objective_name)

    baseline = evaluate(baseline_point)
    if not baseline.admissible:
        raise ValueError("inadmissible baseline")
    threshold = to_fraction(failure_threshold)
    evaluations = tuple(map(evaluate, candidate_points))
    winners = [e for e in evaluations if e.admissible
               and e.objective_interval.lower > baseline.objective_interval.upper
               and all(e.intervals[k].lower >= to_fraction(v) for k, v in (extra_min_bounds or {}).items())]
    winners.sort(key=lambda e: e.objective_interval.lower, reverse=True)
    failures = tuple(e for e in evaluations if e.admissible and e.intervals[failure_observable].upper < threshold)
    rejected = tuple(e for e in evaluations if e.unsat_core or e.safety_violations)
    return OptimizationReport(baseline, evaluations, tuple(winners), failures, rejected,
                              failure_observable, threshold, objective_name)


@dataclass(frozen=True)
class OEDResult(CanonicalMixin):
    recommended_point: Mapping
    max_gap: Fraction
    interval_a: RatInterval
    interval_b: RatInterval
    observable_name: str
    units: Mapping
    candidate_ref_ids: tuple


def design_discriminating_experiment(model_a, set_a, model_b, set_b, candidate_points, *, observable_name):
    units = {v.name: v.unit for v in model_a.operating_vars}
    if (units != {v.name: v.unit for v in model_b.operating_vars}
            or model_a.observable(observable_name).unit != model_b.observable(observable_name).unit):
        raise ValueError("incompatible design domains or observable units")
    best = None
    ids = tuple("fcg:" + m.canonical_sha256() for m in (model_a, model_b))
    for p in candidate_points:
        a, b = (evaluate_robust(m, s, p, objective_name=observable_name)
                for m, s in ((model_a, set_a), (model_b, set_b)))
        if not (a.admissible and b.admissible):
            continue
        x, y = a.objective_interval, b.objective_interval
        gap = x.gap(y)
        if best is None or gap > best.max_gap:
            best = OEDResult(a.operating_point, gap, x, y, observable_name, items_view(units), ids)
    if best is None:
        raise ValueError("no jointly admissible experiment")
    return best
