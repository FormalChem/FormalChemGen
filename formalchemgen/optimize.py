"""Finite-grid robust optimization and max-gap design over outer covers."""
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from fractions import Fraction
from heapq import heapify, heappop, heappush
from itertools import count
from time import monotonic

from .audit import ExternalReference, ExternalReferenceComparison
from .canonical import CanonicalMixin, items_view, to_fraction
from .constraints import screen_operating_point
from .inversion import hull
from .intervals import Budget, BudgetExceeded, RatInterval, bounded
from .model import exact_point


@dataclass(frozen=True)
class RobustEvaluation(CanonicalMixin):
    operating_point: Mapping
    admissible: bool
    intervals: Mapping
    objective_interval: RatInterval | None
    unsat_core: tuple
    safety_violations: tuple
    model_intervals: Mapping
    paired_gain_interval: RatInterval | None = None


def evaluate_robust(model, feasible_set, operating_point, *, objective_name, discrepancy_delta=None):
    point = exact_point(operating_point)
    check = screen_operating_point(model, point)
    if check.status != "sat":
        return RobustEvaluation(point, False, {}, None, check.unsat_core, (), {})
    if not feasible_set.outer:
        raise ValueError("empty parameter set")
    # For scalar upper/lower bounds, checking the hull is equivalent to checking every leaf.
    raw = hull({o.name: o.enclose(box, point) for o in model.observables} for box in feasible_set.outer)
    delta = feasible_set.discrepancy_delta if discrepancy_delta is None else discrepancy_delta
    ranges = {o.name: o.predict(raw, delta, point) for o in model.observables}
    violations = tuple(s.constraint_id for s in model.safety_specs
                       if (s.upper_bound is not None and ranges[s.observable_name].upper > s.upper_bound)
                       or (s.lower_bound is not None and ranges[s.observable_name].lower < s.lower_bound))
    return RobustEvaluation(point, not violations, items_view(ranges), ranges[objective_name], (), violations, items_view(raw))


def _eval_raw(model, spec, box, point):
    observables = (spec,) if spec.discrepancy_propagation is None else model.observables
    return {o.name: o.enclose(box, point) for o in observables}


def evaluate_paired_gain(model, feasible_set, operating_point, baseline_point, *, objective_name,
                         discrepancy_delta=None, max_splits=512, base_leaf_raw=None,
                         max_bits=4096, max_sec=10) -> RatInterval:
    """Enclose gain over shared parameter boxes with independent discrepancies.

    If supplied, base_leaf_raw must contain the baseline enclosures for this
    model and objective in feasible_set.outer order.
    """
    outer = feasible_set.outer
    if not outer:
        raise ValueError("empty parameter set")
    if type(max_splits) is not int or max_splits < 0:
        raise ValueError("max_splits must be a nonnegative integer")
    if base_leaf_raw is not None and len(base_leaf_raw) != len(outer):
        raise ValueError("baseline cache length mismatch")
    budget = Budget(max_bits=max_bits, max_leaves=max_splits * 4 + len(outer), max_depth=64, max_sec=max_sec)
    started = monotonic()
    spec = model.observable(objective_name)
    point, baseline = exact_point(operating_point), exact_point(baseline_point)
    delta = feasible_set.discrepancy_delta if discrepancy_delta is None else discrepancy_delta
    prior_widths = {p.name: p.prior.width for p in model.parameters}
    seq = count()

    def entry(box, raw_base=None):
        raw = _eval_raw(model, spec, box, point)
        if raw_base is None:
            raw_base = _eval_raw(model, spec, box, baseline)
        diff = spec.predict(raw, delta, point) - spec.predict(raw_base, delta, baseline)
        return diff.lower, next(seq), box, diff

    def split(box):
        widths = {k: iv.width for k, iv in box.items() if iv.upper > iv.lower}
        signs = spec.monotonic_signs or {}
        axes = [k for k in widths if signs.get(k, 1) != 0] or widths
        if not axes:
            return None
        key = max(axes, key=lambda k: (widths[k] / prior_widths[k] if prior_widths.get(k) else widths[k], k))
        iv = box[key]
        mid = iv.mid
        return (entry(dict(box, **{key: RatInterval(iv.lower, mid)})),
                entry(dict(box, **{key: RatInterval(mid, iv.upper)})))

    # Complete the initial cover even if no refinement time is available.
    heap = [entry(box, None if base_leaf_raw is None else base_leaf_raw[i]) for i, box in enumerate(outer)]
    heapify(heap)
    any_nonpositive_upper = any(item[3].upper <= 0 for item in heap)
    splits = 0
    while splits < max_splits and heap[0][0] <= 0 and not any_nonpositive_upper:
        if monotonic() - started >= budget.max_sec:
            break
        parent = heappop(heap)
        try:
            children = bounded(lambda: split(parent[2]), budget)
        except BudgetExceeded:
            children = None
        # Commit both children together, or retain the full parent enclosure.
        if children is None or monotonic() - started >= budget.max_sec:
            heappush(heap, parent)
            break
        for child in children:
            heappush(heap, child)
        splits += 1
        any_nonpositive_upper = any(child[3].upper <= 0 for child in children)
    return RatInterval(heap[0][0], max(item[3].upper for item in heap))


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
    external_comparisons: tuple[ExternalReferenceComparison, ...] = ()
    dominance_mode: str = "uncoupled"


def optimize_operating_window(model, feasible_set, candidate_points, *, baseline_point, objective_name,
                              failure_observable, failure_threshold, extra_min_bounds=None,
                              external_references: Sequence[ExternalReference] = (),
                              dominance_mode="uncoupled", paired_refinement_budget=512):
    if dominance_mode not in ("uncoupled", "paired"):
        raise ValueError("invalid dominance_mode")

    def evaluate(point):
        return evaluate_robust(model, feasible_set, point, objective_name=objective_name)

    def meets_bounds(e):
        return all(e.intervals[k].lower >= to_fraction(v) for k, v in (extra_min_bounds or {}).items())

    baseline = evaluate(baseline_point)
    # A historical baseline can violate a safety bound. Compare its measured regime
    # without admitting it as a candidate or proposing its reproduction.
    if baseline.objective_interval is None:
        raise ValueError("inadmissible baseline")
    threshold = to_fraction(failure_threshold)
    evaluations = tuple(map(evaluate, candidate_points))
    if dominance_mode == "uncoupled":
        winners = [e for e in evaluations if e.admissible
                   and e.objective_interval.lower > baseline.objective_interval.upper and meets_bounds(e)]
        winners.sort(key=lambda e: e.objective_interval.lower, reverse=True)
    else:
        spec = model.observable(objective_name)
        base_leaf_raw = tuple(_eval_raw(model, spec, box, baseline.operating_point) for box in feasible_set.outer)

        def paired(e):
            if not e.admissible or not meets_bounds(e):
                return e
            same = e.operating_point == baseline.operating_point
            if not same and e.objective_interval.upper <= baseline.objective_interval.lower:
                gain = e.objective_interval - baseline.objective_interval
            else:
                separated = e.objective_interval.lower > baseline.objective_interval.upper
                gain = evaluate_paired_gain(model, feasible_set, e.operating_point, baseline.operating_point,
                    objective_name=objective_name, base_leaf_raw=base_leaf_raw,
                    max_splits=0 if same or separated else paired_refinement_budget)
            return replace(e, paired_gain_interval=gain)

        evaluations = tuple(map(paired, evaluations))
        winners = [e for e in evaluations if e.paired_gain_interval is not None and e.paired_gain_interval.lower > 0]
        winners.sort(key=lambda e: e.paired_gain_interval.lower, reverse=True)
    failures = tuple(e for e in evaluations if e.admissible and e.intervals[failure_observable].upper < threshold)
    rejected = tuple(e for e in evaluations if e.unsat_core or e.safety_violations)
    comparisons = []
    if external_references:
        if dominance_mode == "paired":
            beats = bool(winners and winners[0].paired_gain_interval is not None
                         and winners[0].paired_gain_interval.lower > 0)
            notes = ("Same model, shared theta, independent discrepancy (paired gain > 0; marginal intervals may overlap)"
                     if baseline.admissible else "Historical inadmissible baseline; paired shared-theta "
                     "independent-discrepancy gain > 0 (marginal intervals may overlap)")
        else:
            beats = bool(winners and winners[0].objective_interval.lower > baseline.objective_interval.upper)
            notes = "Same model and discrepancy" if baseline.admissible else "Historical comparison only"
        comparisons.append(ExternalReferenceComparison(
            "baseline", "Same-structure baseline", "same_structure_baseline", baseline.objective_interval,
            winners[0].objective_interval if winners else None, beats, notes))
    for ref in external_references:
        if model.observable(ref.observable_name).unit != ref.unit:
            raise ValueError("incompatible external reference unit")
        candidate = winners[0].intervals[ref.observable_name] if winners else None
        comparisons.append(ExternalReferenceComparison(
            ref.reference_id, ref.label, ref.regime_kind, ref.measured_interval, candidate,
            candidate is not None and candidate.lower > ref.measured_interval.upper,
            "External comparison only: " + ", ".join(ref.changed_factors)))
    return OptimizationReport(baseline, evaluations, tuple(winners), failures, rejected,
                              failure_observable, threshold, objective_name, tuple(comparisons), dominance_mode)


@dataclass(frozen=True)
class OEDResult(CanonicalMixin):
    recommended_point: Mapping | None
    max_gap: Fraction
    interval_a: RatInterval | None
    interval_b: RatInterval | None
    observable_name: str
    units: Mapping
    candidate_ref_ids: tuple
    discriminating: bool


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
            best = OEDResult(a.operating_point if gap > 0 else None, gap, x, y, observable_name,
                             items_view(units), ids, gap > 0)
    if best is None:
        return OEDResult(None, Fraction(0), None, None, observable_name, items_view(units), ids, False)
    return best
